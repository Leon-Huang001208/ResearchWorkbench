import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react';
import { ChipSettingsModal, IndicatorManagerModal } from './AssetChartModals';
import { AssetChipPanel } from './AssetChipPanel';
import { ShellIcon } from './icons';
import type {
  AssetChartActions,
  AssetChartBenchmarkEntry,
  AssetChartControllerBridge,
  AssetChartViewModel,
} from './workspace-types';

const MULTIDAY_OPTIONS: ReadonlyArray<readonly [string, string]> = Array.from({ length: 10 }, (_, idx) => {
  const d = String(idx + 1);
  return [d, `${d}日`] as const;
});

const DEFAULT_CHART_VIEW_MODEL: AssetChartViewModel = {
  version: 0,
  isTimeshare: false,
  isLineMode: false,
  isMinuteK: false,
  chartLoadingEmpty: false,
  hideChipPanel: false,
  supportsIntraday: true,
  sourceFrequency: 'day',
  activePeriod: 'day',
  multidayCount: 1,
  periodOptions: [
    { id: 'timeshare', label: '分时', active: false, disabled: false },
    { id: 'multiday', label: '多日', active: false, disabled: false },
    { id: '1m', label: '1分', active: false, disabled: false },
    { id: '5m', label: '5分', active: false, disabled: false },
    { id: '15m', label: '15分', active: false, disabled: false },
    { id: '30m', label: '30分', active: false, disabled: false },
    { id: '60m', label: '60分', active: false, disabled: false },
    { id: '120m', label: '120分', active: false, disabled: false },
    { id: 'day', label: '日K', active: true, disabled: false },
    { id: 'week', label: '周K', active: false, disabled: false },
    { id: 'month', label: '月K', active: false, disabled: false },
  ],
  adjustment: 'qfq',
  adjustmentLabel: '前复权',
  adjustmentOptions: [
    ['qfq', '前复权'],
    ['hfq', '后复权'],
    ['none', '不复权'],
  ],
  hideAdjustment: false,
  disableAdjustment: true,
  overlay: 'ma',
  overlayLabel: 'MA',
  overlayOptions: [
    ['ma', 'MA'],
    ['boll', 'BOLL'],
    ['none', '裸K'],
  ],
  enabledMA: [5, 10, 20, 60, 120, 250],
  hideOverlay: false,
  hideBenchmark: false,
  hideAnnotate: false,
  showF9Trigger: false,
  intradayStatusText: '',
  historyStatusText: '',
  showHistoryStatus: false,
  historyPending: false,
  historyCancelling: false,
  historyRetryVisible: false,
  historyRetryDisabled: true,
  benchmark: {
    symbol: '',
    name: '',
    loading: false,
    error: '',
    hasBars: false,
    presets: [
      { symbol: '000300.SH', name: '沪深300' },
      { symbol: '000001.SH', name: '上证指数' },
      { symbol: '399006.SZ', name: '创业板指' },
      { symbol: '000688.SH', name: '科创50' },
      { symbol: '000905.SH', name: '中证500' },
      { symbol: 'HSTECH', name: '恒生科技' },
    ],
    watchlist: [],
  },
  annotations: [
    { id: 'volume_anomaly', label: '量能异动', hint: '20日均量≥2x · 副图标倍数', checked: false, disabled: false },
    { id: 'platform_breakout', label: '平台突破', hint: '20日横盘振幅≤18%箱体', checked: false, disabled: false },
    { id: 'chanlun_stroke', label: '缠论笔', hint: '严格笔 · 端点价 · 中枢', checked: false, disabled: false },
    { id: 'morphology', label: '形态学', hint: '吞没/启明/锤子 · W底/M头/头肩', checked: false, disabled: false },
    { id: 'event_markers', label: '事件节点', hint: '财/红/回/公 · 底部事件轨', checked: false, disabled: false },
  ],
  readout: {
    mode: 'empty',
    emptyText: '没有可绘制的有效日期历史记录。不会生成模拟行情。',
    items: [],
  },
  overlayItems: [],
  layout: {
    top: 26,
    mainHeight: 300,
    panelStep: 100,
    panelPlotOffset: 28,
    panelPlotHeight: 68,
    height: 576,
    bottomReserve: 50,
    viewportLocked: false,
    panels: ['volume', 'macd'],
  },
  chartHeight: 576,
  chartDataset: {
    visibleStart: '0',
    visibleEnd: '0',
    visibleCount: '0',
    activeIndex: '-1',
    selectedDate: '',
    selectedOutsideView: 'false',
    period: 'day',
    overlay: 'ma',
    enabledMa: '5,10,20,60,120,250',
    panels: 'volume,macd',
    adjustment: 'qfq',
  },
  echartsMissing: false,
  panelHeaders: [],
  showResizer: false,
  resizerTop: 326,
  showPriceScale: true,
  priceScaleTop: 26,
  priceScaleHeight: 300,
  priceScale: 1,
  isPriceScaled: false,
  showPanelControls: true,
  panels: ['volume', 'macd'],
  activePanel: 'macd',
  favorites: ['volume', 'macd', 'kdj', 'rsi', 'boll', 'wr', 'sar'],
  indicatorSettings: {
    volume: { short: 5, long: 10 },
    macd: { fast: 12, slow: 26, signal: 9 },
    kdj: { period: 9, k: 3, d: 3 },
    rsi: { short: 6, middle: 12, long: 24, period: 14 },
    boll: { period: 20, deviation: 2 },
    wr: { long: 10, short: 6 },
    sar: { step: 0.02, maximum: 0.2 },
    dmi: { period: 14, adx: 6 },
    cci: { period: 14 },
    bias: { short: 6, middle: 12, long: 24 },
    roc: { period: 12, average: 6 },
    obv: { average: 30 },
    vr: { period: 26, average: 6 },
    emv: { period: 14, average: 9 },
    atr: { period: 14 },
  },
  indicatorCatalog: [
    { id: 'volume', name: '成交量', group: '成交量指标' },
    { id: 'macd', name: 'MACD', group: '趋势指标' },
    { id: 'kdj', name: 'KDJ', group: '反趋势指标' },
    { id: 'rsi', name: 'RSI', group: '反趋势指标' },
    { id: 'boll', name: 'BOLL', group: '波动指标' },
    { id: 'wr', name: 'W&R', group: '反趋势指标' },
    { id: 'sar', name: 'SAR', group: '趋势指标' },
    { id: 'dmi', name: 'DMI', group: '趋势指标' },
    { id: 'cci', name: 'CCI', group: '反趋势指标' },
    { id: 'bias', name: 'BIAS', group: '反趋势指标' },
    { id: 'roc', name: 'ROC', group: '趋势指标' },
    { id: 'obv', name: 'OBV', group: '能量指标' },
    { id: 'vr', name: 'VR', group: '能量指标' },
    { id: 'emv', name: 'EMV', group: '量价指标' },
    { id: 'atr', name: 'ATR', group: '波动指标' },
  ],
  unavailableIndicators: [
    { id: 'pe', name: '市盈率', group: '估值与持仓', reason: '尚未取得同口径市盈率历史序列' },
    { id: 'pb', name: '市净率', group: '估值与持仓', reason: '尚未取得同口径市净率历史序列' },
    { id: 'holding', name: '陆股通持股占比', group: '估值与持仓', reason: '尚未取得逐日持股占比历史序列' },
  ],
  indicatorRules: {
    volume: { short: [5, 1, 250, true], long: [10, 1, 250, true] },
    macd: { fast: [12, 1, 250, true], slow: [26, 2, 250, true], signal: [9, 1, 250, true] },
    kdj: { period: [9, 1, 250, true], k: [3, 1, 250, true], d: [3, 1, 250, true] },
    rsi: { short: [6, 1, 248, true], middle: [12, 2, 249, true], long: [24, 3, 250, true], period: [14, 1, 250, true] },
    boll: { period: [20, 2, 250, true], deviation: [2, 0.1, 10, false] },
    wr: { long: [10, 2, 250, true], short: [6, 1, 249, true] },
    sar: { step: [0.02, 0.001, 1, false], maximum: [0.2, 0.001, 1, false] },
    dmi: { period: [14, 2, 250, true], adx: [6, 1, 250, true] },
    cci: { period: [14, 2, 250, true] },
    bias: { short: [6, 1, 248, true], middle: [12, 2, 249, true], long: [24, 3, 250, true] },
    roc: { period: [12, 1, 250, true], average: [6, 1, 250, true] },
    obv: { average: [30, 1, 250, true] },
    vr: { period: [26, 1, 250, true], average: [6, 1, 250, true] },
    emv: { period: [14, 1, 250, true], average: [9, 1, 250, true] },
    atr: { period: [14, 1, 250, true] },
  },
  presets: [],
  activePresetId: 'default',
  rangeSummary: '第 0–0 条 / 共 0 条',
  chip: {
    status: 'unavailable',
    reasonText: '尚未取得逐日换手率输入，行情快照仍可查看。',
    canLoadChip: false,
    chipLoadDisabled: true,
    chipLoadTitle: '当前日线来源未支持此筹码输入',
    tab: 'statistics',
    windowLabel: '暂无有效窗口',
    note: '换手衰减估算，非实际持仓。',
    settings: {
      algorithm: 'triangle',
      decay: 1,
      peakUpperPct: 10,
      peakLowerPct: 10,
      showPeak: true,
      ageShort: 2,
      ageMiddle: 10,
      ageLong: 100,
      visibleAges: ['long', 'middle', 'short', 'ultra'],
      overlayEnabled: false,
      overlayDays: 100,
    },
    agesMeta: [
      { id: 'long', name: '长线筹码', color: '#c96532' },
      { id: 'middle', name: '中线筹码', color: '#ee913d' },
      { id: 'short', name: '短线筹码', color: '#efc956' },
      { id: 'ultra', name: '超短筹码', color: '#e9ef73' },
    ],
    stats: null,
  },
};

type OpenPopoverKind = '' | 'multiday' | 'adjustment' | 'overlay' | 'benchmark' | 'annotate';

function clamp(v: number, low: number, high: number): number {
  return Math.min(high, Math.max(low, v));
}

function typeLabelFor(assetType?: string): string {
  const map: Record<string, string> = {
    stock: '个股',
    index: '指数',
    etf: 'ETF',
    fund: '基金',
    bond: '债券',
  };
  return (assetType && map[assetType]) || '';
}

interface KlineTightDropdownProps {
  kind: 'multiday' | 'adjustment' | 'overlay';
  value: string;
  label: string;
  options: ReadonlyArray<readonly [string, string]>;
  active?: boolean;
  hidden?: boolean;
  disabled?: boolean;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSelect: (value: string) => void;
  selectClass: string;
  selectDataAttr: Record<string, string>;
  selectName: string;
  ariaLabel: string;
  extraClass?: string;
  optionActionPrefix?: string;
  columns?: 1 | 2;
}

function KlineTightDropdown({
  kind,
  value,
  label,
  options,
  active = false,
  hidden = false,
  disabled = false,
  open,
  onOpenChange,
  onSelect,
  selectClass,
  selectDataAttr,
  selectName,
  ariaLabel,
  extraClass = '',
  optionActionPrefix = '',
  columns = 1,
}: KlineTightDropdownProps) {
  const rootRef = useRef<HTMLDivElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const optionRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const prevLabelRef = useRef(label);
  const [rollSeq, setRollSeq] = useState(0);
  const [hoveredIdx, setHoveredIdx] = useState<number | null>(null);
  const [menuPos, setMenuPos] = useState<{
    left: number;
    top: number;
    minWidth: number;
    above: boolean;
  } | null>(null);
  const [glider, setGlider] = useState<{
    x: number;
    y: number;
    w: number;
    h: number;
    visible: boolean;
    instant: boolean;
  }>({ x: 0, y: 0, w: 0, h: 0, visible: false, instant: true });

  const selectedIdx = Math.max(
    0,
    options.findIndex(([optVal]) => String(optVal) === String(value)),
  );
  const targetIdx = hoveredIdx !== null ? hoveredIdx : selectedIdx;
  const isGrid = columns > 1;

  useEffect(() => {
    if (prevLabelRef.current !== label) {
      prevLabelRef.current = label;
      setRollSeq((seq) => seq + 1);
    }
  }, [label]);

  useEffect(() => {
    if ((hidden || disabled) && open) {
      onOpenChange(false);
    }
  }, [hidden, disabled, open, onOpenChange]);

  const positionGlider = useCallback((idx: number, instant: boolean) => {
    const optEl = optionRefs.current[idx];
    if (!optEl) return;
    const w = optEl.offsetWidth || 0;
    const h = optEl.offsetHeight || 0;
    const x = (optEl.offsetLeft || 0) - 4;
    const y = (optEl.offsetTop || 0) - 4;
    if (!w || !h) return;
    setGlider({ x, y, w, h, visible: true, instant });
    if (instant && typeof window !== 'undefined' && typeof window.requestAnimationFrame === 'function') {
      window.requestAnimationFrame(() => {
        setGlider((prev) => (prev.instant ? { ...prev, instant: false } : prev));
      });
    }
  }, []);

  useLayoutEffect(() => {
    if (!open) {
      setHoveredIdx(null);
      return;
    }
    const trigger = triggerRef.current;
    const menu = menuRef.current;
    if (trigger && menu && typeof trigger.getBoundingClientRect === 'function') {
      const rect = trigger.getBoundingClientRect();
      if (rect && rect.width > 0) {
        const vw = typeof window !== 'undefined' ? window.innerWidth || 1280 : 1280;
        const vh = typeof window !== 'undefined' ? window.innerHeight || 800 : 800;
        const gap = 4;
        const minWidth = Math.ceil(rect.width);
        const mRect = menu.getBoundingClientRect?.();
        let left = Math.round(rect.left);
        let top = Math.round(rect.bottom + gap);
        let above = false;
        if (mRect && mRect.width > 0) {
          const effW = Math.max(mRect.width, minWidth);
          if (left + effW > vw - 8) left = Math.max(8, Math.round(vw - effW - 8));
          if (left < 8) left = 8;
          if (top + mRect.height > vh - 8 && rect.top - gap - mRect.height >= 8) {
            top = Math.round(rect.top - gap - mRect.height);
            above = true;
          } else if (top + mRect.height > vh - 8) {
            top = Math.max(8, Math.round(vh - mRect.height - 8));
          }
        }
        setMenuPos({ left, top, minWidth, above });
      }
    }
    positionGlider(selectedIdx, true);
  }, [open, selectedIdx, positionGlider]);

  useEffect(() => {
    if (!open) return;
    positionGlider(targetIdx, false);
  }, [open, targetIdx, positionGlider]);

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
      } else if (event.key === 'ArrowDown') {
        event.preventDefault();
        setHoveredIdx((prev) => ((prev !== null ? prev : selectedIdx) + 1) % options.length);
      } else if (event.key === 'ArrowUp') {
        event.preventDefault();
        setHoveredIdx((prev) => ((prev !== null ? prev : selectedIdx) - 1 + options.length) % options.length);
      } else if (event.key === 'Enter' && hoveredIdx !== null && options[hoveredIdx]) {
        event.preventDefault();
        onSelect(options[hoveredIdx][0]);
        onOpenChange(false);
      }
    };
    const onViewportMove = () => onOpenChange(false);
    document.addEventListener('click', onDocClick);
    document.addEventListener('keydown', onDocKeyDown, true);
    window.addEventListener('resize', onViewportMove);
    window.addEventListener('scroll', onViewportMove, true);
    return () => {
      document.removeEventListener('click', onDocClick);
      document.removeEventListener('keydown', onDocKeyDown, true);
      window.removeEventListener('resize', onViewportMove);
      window.removeEventListener('scroll', onViewportMove, true);
    };
  }, [open, selectedIdx, hoveredIdx, options, onOpenChange, onSelect]);

  return (
    <div
      ref={rootRef}
      className={`kline-tight-dropdown${extraClass ? ` ${extraClass}` : ''}${isGrid ? ' is-grid' : ''}${active ? ' is-active' : ''}${open ? ' is-open' : ''}`}
      data-kline-dropdown={kind}
      hidden={hidden}
    >
      <select
        className={`${selectClass}${active ? ' is-active' : ''} rwb-sr-only`}
        {...selectDataAttr}
        name={selectName}
        aria-label={ariaLabel}
        tabIndex={-1}
        aria-hidden="true"
        hidden={hidden}
        disabled={disabled}
        value={String(value)}
        onChange={(event) => onSelect(event.currentTarget.value)}
      >
        {options.map(([optVal, optLbl]) => (
          <option key={optVal} value={optVal}>
            {optLbl}
          </option>
        ))}
      </select>
      <button
        ref={triggerRef}
        type="button"
        className={`kline-tight-trigger${active ? ' is-active' : ''}`}
        data-kline-dropdown-trigger={kind}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={ariaLabel}
        disabled={disabled}
        onClick={(event) => {
          event.stopPropagation();
          if (!disabled) onOpenChange(!open);
        }}
      >
        <span
          key={rollSeq}
          className={rollSeq > 0 ? 'kline-tight-value is-rolling' : 'kline-tight-value'}
          data-kline-dropdown-value=""
        >
          {label}
        </span>
      </button>
      <div
        ref={menuRef}
        className={`kline-tight-menu${isGrid ? ' is-grid' : ''}${menuPos?.above ? ' is-above' : ''}`}
        data-kline-dropdown-menu={kind}
        role="listbox"
        aria-label={ariaLabel}
        aria-hidden={!open}
        style={
          menuPos
            ? {
                left: `${menuPos.left}px`,
                top: `${menuPos.top}px`,
                minWidth: `${menuPos.minWidth}px`,
                transformOrigin: menuPos.above ? 'bottom left' : 'top left',
              }
            : undefined
        }
        onMouseLeave={() => setHoveredIdx(null)}
      >
        <span
          className={`kline-tight-glider${glider.instant ? ' is-instant' : ''}`}
          data-kline-dropdown-glider=""
          aria-hidden="true"
          style={
            glider.visible
              ? {
                  width: `${glider.w}px`,
                  height: `${glider.h}px`,
                  transform: `translate3d(${glider.x}px, ${glider.y}px, 0)`,
                  opacity: 1,
                }
              : undefined
          }
        />
        {options.map(([optVal, optLbl], idx) => {
          const selected = String(optVal) === String(value);
          return (
            <button
              key={optVal}
              ref={(node) => {
                optionRefs.current[idx] = node;
              }}
              type="button"
              role="option"
              className={`kline-tight-option${selected ? ' is-selected' : ''}`}
              data-kline-dropdown-option={kind}
              data-value={optVal}
              data-asset-chart-action={optionActionPrefix ? `${optionActionPrefix}${optVal}` : undefined}
              aria-selected={selected}
              onMouseEnter={() => setHoveredIdx(idx)}
              onFocus={() => setHoveredIdx(idx)}
              onClick={(event) => {
                event.stopPropagation();
                onSelect(optVal);
                onOpenChange(false);
              }}
            >
              {optLbl}
            </button>
          );
        })}
      </div>
    </div>
  );
}

interface BenchmarkPickerPopoverProps {
  benchmark: AssetChartViewModel['benchmark'];
  hidden: boolean;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSelect: (symbol: string, name?: string) => void;
  onSearch: (query: string) => Promise<AssetChartBenchmarkEntry[]>;
}

function BenchmarkPickerPopover({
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

interface AnnotatePopoverProps {
  annotations: AssetChartViewModel['annotations'];
  hidden: boolean;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onToggle: (id: string, checked: boolean) => void;
  onBulk: (enabled: boolean) => void;
}

function AnnotatePopover({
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

export interface AssetChartTerminalProps {
  controller?: AssetChartControllerBridge | null;
  snapshot?: AssetChartViewModel | null;
  actions?: Partial<AssetChartActions>;
}

const NOOP_SUBSCRIBE = () => () => {};

export function AssetChartTerminal({
  controller = null,
  snapshot = null,
  actions: customActions,
}: AssetChartTerminalProps) {
  const rootRef = useRef<HTMLElement | null>(null);
  const stageRef = useRef<HTMLDivElement | null>(null);
  const mainCanvasRef = useRef<HTMLDivElement | null>(null);
  const chipCanvasRef = useRef<HTMLDivElement | null>(null);
  const chipPanelRef = useRef<HTMLElement | null>(null);

  const subscribe = useCallback(
    (listener: () => void) => (controller ? controller.subscribe(listener) : NOOP_SUBSCRIBE()),
    [controller],
  );
  const getSnapshot = useCallback(
    () => (controller ? controller.getViewModel() : snapshot || DEFAULT_CHART_VIEW_MODEL),
    [controller, snapshot],
  );
  const vm = useSyncExternalStore(subscribe, getSnapshot, getSnapshot);

  const [openPopover, setOpenPopover] = useState<OpenPopoverKind>('');
  const [indicatorModal, setIndicatorModal] = useState<{
    open: boolean;
    mode: 'manage' | 'add' | 'replace';
    anchor: string;
  }>({ open: false, mode: 'manage', anchor: '' });
  const [chipSettingsOpen, setChipSettingsOpen] = useState(false);
  const [draggingResizer, setDraggingResizer] = useState(false);
  const [draggingPriceScale, setDraggingPriceScale] = useState(false);

  const resizerDragRef = useRef<{ startY: number; startMain: number; usable: number; moved: boolean; latestRatio: number | null } | null>(null);
  const priceScaleDragRef = useRef<{ startY: number; startScale: number; moved: boolean } | null>(null);
  const lastTapRef = useRef<{ kind: '' | 'main' | 'price'; time: number; y: number }>({ kind: '', time: 0, y: 0 });

  const resolvedActions = useMemo<Partial<AssetChartActions>>(
    () => ({
      ...(controller?.actions || {}),
      ...(customActions || {}),
    }),
    [controller, customActions],
  );

  // Attach ECharts & range controller to React refs once per controller lifecycle.
  useEffect(() => {
    if (!controller || !rootRef.current) return;
    const detach = controller.attachReactHost({
      rootEl: rootRef.current,
      stageEl: stageRef.current,
      mainCanvasEl: mainCanvasRef.current,
      chipCanvasEl: chipCanvasRef.current,
      chipPanelEl: chipPanelRef.current,
    });
    return () => {
      detach?.();
    };
  }, [controller]);

  // Keep chip ECharts instance synced when chip panel visibility toggles (e.g. 分时 <-> 日K).
  useEffect(() => {
    if (!controller) return;
    controller.syncReactChipHost?.(chipCanvasRef.current, chipPanelRef.current);
  }, [controller, vm.hideChipPanel]);

  // Live theme / market-color synchronization when mounted standalone or inside app shell.
  useEffect(() => {
    if (!controller?.refreshTheme || typeof MutationObserver === 'undefined' || typeof document === 'undefined' || !document.documentElement) {
      return;
    }
    const observer = new MutationObserver(() => {
      controller.refreshTheme?.();
    });
    observer.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ['data-theme', 'data-theme-preset', 'data-market-color'],
    });
    return () => observer.disconnect();
  }, [controller]);

  // Window pointer move/up handlers for main-height resizer and price-scale drag.
  useEffect(() => {
    if (!draggingResizer && !draggingPriceScale) return;
    const onPointerMove = (event: PointerEvent) => {
      const y = Number(event.clientY) || 0;
      if (resizerDragRef.current) {
        const drag = resizerDragRef.current;
        const dy = y - drag.startY;
        if (!drag.moved && Math.abs(dy) < 2) return;
        drag.moved = true;
        event.preventDefault?.();
        const nextRatio = clamp((drag.startMain + dy) / drag.usable, 0.28, 0.82);
        drag.latestRatio = nextRatio;
        resolvedActions.setMainHeightRatio?.(nextRatio, false);
      } else if (priceScaleDragRef.current) {
        const drag = priceScaleDragRef.current;
        const dy = y - drag.startY;
        if (!drag.moved && Math.abs(dy) < 2) return;
        drag.moved = true;
        event.preventDefault?.();
        const nextScale = clamp(drag.startScale * Math.exp(-dy / 160), 0.3, 4);
        resolvedActions.setPriceScale?.(nextScale);
      }
    };
    const onPointerEnd = () => {
      if (resizerDragRef.current) {
        const drag = resizerDragRef.current;
        resizerDragRef.current = null;
        setDraggingResizer(false);
        if (drag.moved && drag.latestRatio !== null) {
          resolvedActions.setMainHeightRatio?.(drag.latestRatio, true);
        }
      }
      if (priceScaleDragRef.current) {
        priceScaleDragRef.current = null;
        setDraggingPriceScale(false);
      }
    };
    window.addEventListener('pointermove', onPointerMove);
    window.addEventListener('pointerup', onPointerEnd);
    window.addEventListener('pointercancel', onPointerEnd);
    window.addEventListener('blur', onPointerEnd);
    return () => {
      window.removeEventListener('pointermove', onPointerMove);
      window.removeEventListener('pointerup', onPointerEnd);
      window.removeEventListener('pointercancel', onPointerEnd);
      window.removeEventListener('blur', onPointerEnd);
    };
  }, [draggingResizer, draggingPriceScale, resolvedActions]);

  const handleBenchmarkSearch = useCallback(
    (q: string) => {
      if (resolvedActions.searchBenchmark) return resolvedActions.searchBenchmark(q);
      const needle = q.trim().toLowerCase();
      return Promise.resolve(
        vm.benchmark.presets.filter(
          (item) =>
            item.symbol.toLowerCase().includes(needle) || item.name.toLowerCase().includes(needle),
        ),
      );
    },
    [resolvedActions, vm.benchmark.presets],
  );

  const stripItems = useMemo(() => {
    const known = new Set(vm.indicatorCatalog.map((item) => item.id));
    const list: string[] = [];
    for (const id of [...vm.favorites, ...vm.panels]) {
      if (known.has(id) && !list.includes(id)) list.push(id);
    }
    return list;
  }, [vm.favorites, vm.panels, vm.indicatorCatalog]);

  const activeMultidayStr = String(vm.multidayCount || 1);

  return (
    <section
      ref={rootRef}
      className={`asset-market-terminal${vm.chartLoadingEmpty ? ' is-chart-loading' : ''}`}
      data-rwb-react-chart="true"
      aria-label="行情与技术指标"
    >
      <div className="asset-chart-toolbar">
        <div className="kline-period-group" role="group" aria-label="行情周期">
          {vm.periodOptions.map((opt) => {
            if (vm.supportsIntraday && opt.id === 'multiday') {
              return (
                <React.Fragment key="multiday">
                  <KlineTightDropdown
                    kind="multiday"
                    value={activeMultidayStr}
                    label={`${activeMultidayStr}日`}
                    options={MULTIDAY_OPTIONS}
                    active={vm.activePeriod === 'multiday'}
                    open={openPopover === 'multiday'}
                    onOpenChange={(next) => setOpenPopover(next ? 'multiday' : '')}
                    onSelect={(val) => {
                      const days = Number(val);
                      if (Number.isInteger(days) && days >= 1 && days <= 10) {
                        resolvedActions.setPeriod?.(`multiday-${days}`);
                      }
                    }}
                    selectClass="kline-multiday-select"
                    selectDataAttr={{ 'data-asset-chart-multiday': '' }}
                    selectName="multiday"
                    ariaLabel="多日分时天数"
                    columns={2}
                  />
                  <span className="kline-period-sep" aria-hidden="true" />
                </React.Fragment>
              );
            }
            return (
              <React.Fragment key={opt.id}>
                <button
                  type="button"
                  className={`kline-btn${opt.active ? ' active' : ''}`}
                  data-asset-chart-action={`period-${opt.id}`}
                  aria-pressed={opt.active}
                  disabled={opt.disabled}
                  onClick={() => resolvedActions.setPeriod?.(opt.id)}
                >
                  {opt.label}
                </button>
                {vm.supportsIntraday && opt.id === '120m' ? (
                  <span className="kline-period-sep" aria-hidden="true" />
                ) : null}
              </React.Fragment>
            );
          })}
        </div>

        <span
          className="asset-intraday-status"
          data-asset-intraday-status=""
          role="status"
          hidden={!vm.intradayStatusText}
        >
          {vm.intradayStatusText}
        </span>

        <span
          className="asset-history-status"
          data-asset-history-status=""
          role="status"
          hidden={!vm.showHistoryStatus}
        >
          {vm.historyStatusText}
        </span>

        <button
          type="button"
          className="kline-btn"
          data-asset-chart-action="history-cancel"
          aria-pressed={false}
          hidden={!vm.historyPending}
          disabled={vm.historyCancelling}
          onClick={() => resolvedActions.cancelHistory?.()}
        >
          取消
        </button>

        <button
          type="button"
          className="kline-btn"
          data-asset-chart-action="history-retry"
          aria-pressed={false}
          hidden={!vm.historyRetryVisible}
          disabled={vm.historyRetryDisabled}
          onClick={() => resolvedActions.retryHistory?.()}
        >
          重试
        </button>

        <div className="kline-toolbar-tools">
          <KlineTightDropdown
            kind="adjustment"
            value={vm.adjustment}
            label={vm.adjustmentLabel}
            options={vm.adjustmentOptions}
            hidden={vm.hideAdjustment}
            disabled={vm.disableAdjustment}
            open={openPopover === 'adjustment'}
            onOpenChange={(next) => setOpenPopover(next ? 'adjustment' : '')}
            onSelect={(val) => {
              resolvedActions.setAdjustment?.(val);
            }}
            selectClass="asset-chart-adjustment"
            selectDataAttr={{ 'data-asset-chart-adjustment': '' }}
            selectName="adjustment"
            ariaLabel="复权方式"
            columns={1}
          />

          <KlineTightDropdown
            kind="overlay"
            value={vm.overlay}
            label={vm.overlayLabel}
            options={vm.overlayOptions}
            hidden={vm.hideOverlay}
            open={openPopover === 'overlay'}
            onOpenChange={(next) => setOpenPopover(next ? 'overlay' : '')}
            onSelect={(val) => {
              resolvedActions.setOverlay?.(val);
            }}
            selectClass="asset-chart-overlay"
            selectDataAttr={{ 'data-asset-chart-overlay': '' }}
            selectName="overlay"
            ariaLabel="主图叠加指标"
            extraClass="asset-overlay-controls"
            optionActionPrefix="overlay-"
            columns={1}
          />

          <BenchmarkPickerPopover
            benchmark={vm.benchmark}
            hidden={vm.hideBenchmark}
            open={openPopover === 'benchmark'}
            onOpenChange={(next) => setOpenPopover(next ? 'benchmark' : '')}
            onSelect={(sym, name) => {
              resolvedActions.selectBenchmark?.(sym, name);
            }}
            onSearch={handleBenchmarkSearch}
          />

          <AnnotatePopover
            annotations={vm.annotations}
            hidden={vm.hideAnnotate}
            open={openPopover === 'annotate'}
            onOpenChange={(next) => setOpenPopover(next ? 'annotate' : '')}
            onToggle={(id, checked) => {
              resolvedActions.toggleAnnotation?.(id, checked);
            }}
            onBulk={(enabled) => {
              resolvedActions.setAllAnnotations?.(enabled);
            }}
          />

          {vm.showF9Trigger ? (
            <button
              type="button"
              className="kline-btn asset-f9-btn"
              data-asset-chart-action="open-f9"
              title="切换到 F9 深度资料（快捷键 F9）"
              onClick={() => resolvedActions.openF9?.()}
            >
              F9 资料
            </button>
          ) : null}
        </div>
      </div>

      <div className="asset-terminal-quote asset-history-readout" data-asset-history="" aria-live="off">
        {vm.readout.mode === 'loading-kline' ? (
          <span className="asset-history-skel" role="status" aria-label="正在加载行情历史">
            <span className="rwb-skel-bar asset-skel-chip-sm" />
            <span className="rwb-skel-bar asset-skel-chip-md" />
            <span className="rwb-skel-bar asset-skel-chip-md" />
            <span className="rwb-skel-bar asset-skel-chip-sm" />
          </span>
        ) : vm.readout.mode === 'loading-timeshare' ? (
          <span className="rwb-inline-skel-pill" role="status" aria-label="正在加载分时行情">
            <i className="rwb-skel-bar" />
          </span>
        ) : vm.readout.mode === 'error' ? (
          <span className="asset-chart-warning">{vm.readout.errorText}</span>
        ) : vm.readout.mode === 'empty' ? (
          <span>{vm.readout.emptyText}</span>
        ) : (
          <>
            {vm.readout.dateText ? (
              <span className="asset-history-date">
                <strong>{vm.readout.dateText}</strong>
              </span>
            ) : null}
            {vm.readout.items.map((item) => (
              <span key={item.label} title={item.title || undefined}>
                {item.label}{' '}
                <strong className={item.tone || undefined}>{item.value}</strong>
              </span>
            ))}
            {vm.readout.eventPill ? (
              <span className="asset-event-pill" title={vm.readout.eventPill.tooltip}>
                {vm.readout.eventPill.label}
              </span>
            ) : null}
            {vm.readout.warning ? (
              <span className="asset-chart-warning">{vm.readout.warning}</span>
            ) : null}
          </>
        )}
      </div>

      <div className={`kline-terminal-layout${vm.hideChipPanel ? ' is-no-chips' : ''}`}>
        <div ref={stageRef} className="asset-kline-stage">
          <div
            className="asset-main-overlay"
            tabIndex={0}
            aria-label="主图指标读数，可横向滚动"
            data-asset-overlay-label=""
            hidden={vm.chartLoadingEmpty}
          >
            {!vm.chartLoadingEmpty
              ? vm.overlayItems.map((item) => (
                  <span
                    key={item.key}
                    style={{ '--asset-series-color': item.color } as React.CSSProperties}
                  >
                    {item.label}: {item.value}
                  </span>
                ))
              : null}
          </div>

          <div
            ref={mainCanvasRef}
            className="asset-terminal-chart"
            style={{ height: `${vm.chartHeight}px` }}
            data-asset-chart=""
            data-asset-echarts=""
            data-visible-start={vm.chartDataset.visibleStart}
            data-visible-end={vm.chartDataset.visibleEnd}
            data-visible-count={vm.chartDataset.visibleCount}
            data-active-index={vm.chartDataset.activeIndex}
            data-selected-date={vm.chartDataset.selectedDate}
            data-selected-outside-view={vm.chartDataset.selectedOutsideView}
            data-period={vm.chartDataset.period}
            data-overlay={vm.chartDataset.overlay}
            data-enabled-ma={vm.chartDataset.enabledMa}
            data-panels={vm.chartDataset.panels}
            data-adjustment={vm.chartDataset.adjustment}
            role="img"
            tabIndex={0}
            aria-label="K线与自定义副图；方向键选择历史交易日"
            onKeyDown={(event) => {
              if (event.altKey || event.ctrlKey || event.metaKey) return;
              const handled = resolvedActions.handleChartKeydown?.(event.key);
              if (handled) event.preventDefault();
            }}
          >
            {vm.echartsMissing ? '图表资源未加载，历史数据仍可读取。' : null}
          </div>

          <div
            className="asset-kline-loading-skel"
            data-asset-chart-skel=""
            role="status"
            aria-label="正在加载 K 线与指标图表"
            hidden={!vm.chartLoadingEmpty}
          >
            <div className="asset-kline-skel-main">
              <span className="rwb-skel-bar asset-kline-skel-bar" />
            </div>
            <div className="asset-kline-skel-sub">
              <span className="rwb-skel-bar asset-kline-skel-bar" />
            </div>
            <div className="asset-kline-skel-sub">
              <span className="rwb-skel-bar asset-kline-skel-bar" />
            </div>
          </div>

          <div
            className="asset-panel-headers"
            data-asset-panel-headers=""
            data-panels={vm.panels.join(',')}
            hidden={vm.isTimeshare || vm.chartLoadingEmpty}
          >
            {!vm.isTimeshare && !vm.chartLoadingEmpty
              ? vm.panelHeaders.map((header) => (
                  <div
                    key={header.id}
                    className={`asset-panel-header${header.active ? ' is-active' : ''}${header.compact ? ' is-compact' : ''}`}
                    style={{ top: `${header.top}px` }}
                    data-asset-panel={header.id}
                  >
                    <button
                      type="button"
                      className="asset-panel-name kline-btn"
                      data-asset-chart-action={`indicator-replace-${header.id}`}
                      aria-label={`替换 ${header.name} 副图`}
                      onClick={() =>
                        setIndicatorModal({ open: true, mode: 'replace', anchor: header.id })
                      }
                    >
                      {header.title}
                    </button>
                    <span
                      className="asset-panel-readout"
                      tabIndex={0}
                      data-asset-panel-readout={header.id}
                    >
                      {header.values.map((val, idx) => (
                        <React.Fragment key={`${header.id}-${val.label}-${idx}`}>
                          {idx > 0 ? ' ' : null}
                          <span style={{ color: val.color }}>
                            {val.label}:{val.formatted}
                          </span>
                        </React.Fragment>
                      ))}
                    </span>
                    <span className="asset-panel-tools">
                      <button
                        type="button"
                        className="kline-btn"
                        data-asset-chart-action={`panel-remove-${header.id}`}
                        aria-label={`移除 ${header.name}`}
                        title="关闭此副图"
                        onClick={() => resolvedActions.removePanel?.(header.id)}
                      >
                        <ShellIcon name="close" className="rwb-chart-inline-icon" />
                      </button>
                    </span>
                  </div>
                ))
              : null}
          </div>

          <div
            className={`asset-main-resizer${draggingResizer ? ' is-dragging' : ''}`}
            data-asset-main-resizer=""
            role="separator"
            aria-orientation="horizontal"
            aria-label="上下拖动调节主K线高度，双击恢复默认"
            title="上下拖动调节主K线高度，双击恢复默认"
            hidden={!vm.showResizer}
            style={{ top: `${vm.resizerTop}px` }}
            onPointerDown={(event) => {
              if (event.button && event.button !== 0) return;
              event.stopPropagation();
              const now = Date.now();
              const y = Number(event.clientY) || 0;
              const prevTap = lastTapRef.current;
              if (
                event.detail >= 2 ||
                (prevTap.kind === 'main' && now - prevTap.time <= 350 && Math.abs(y - prevTap.y) <= 8)
              ) {
                lastTapRef.current = { kind: '', time: 0, y: 0 };
                resolvedActions.resetMainHeightRatio?.();
                return;
              }
              lastTapRef.current = { kind: 'main', time: now, y };
              const usable = Math.max(200, vm.layout.height - vm.layout.top - (vm.layout.bottomReserve || 50));
              resizerDragRef.current = {
                startY: y,
                startMain: vm.layout.mainHeight,
                usable,
                moved: false,
                latestRatio: null,
              };
              setDraggingResizer(true);
            }}
            onDoubleClick={(event) => {
              event.preventDefault();
              event.stopPropagation();
              lastTapRef.current = { kind: '', time: 0, y: 0 };
              resolvedActions.resetMainHeightRatio?.();
            }}
          />

          <div
            className={`asset-price-scale-zone${vm.isPriceScaled ? ' is-scaled' : ''}${draggingPriceScale ? ' is-dragging' : ''}`}
            data-asset-price-scale=""
            role="slider"
            aria-orientation="vertical"
            aria-label="上下拖动缩放主K线纵轴，双击恢复自动"
            title="上下拖动缩放主K线纵轴，双击恢复自动"
            hidden={!vm.showPriceScale}
            style={{ top: `${vm.priceScaleTop}px`, height: `${vm.priceScaleHeight}px` }}
            onPointerDown={(event) => {
              if (event.button && event.button !== 0) return;
              event.stopPropagation();
              const now = Date.now();
              const y = Number(event.clientY) || 0;
              const prevTap = lastTapRef.current;
              if (
                event.detail >= 2 ||
                (prevTap.kind === 'price' && now - prevTap.time <= 350 && Math.abs(y - prevTap.y) <= 8)
              ) {
                lastTapRef.current = { kind: '', time: 0, y: 0 };
                resolvedActions.resetPriceScale?.();
                return;
              }
              lastTapRef.current = { kind: 'price', time: now, y };
              priceScaleDragRef.current = {
                startY: y,
                startScale: vm.priceScale || 1,
                moved: false,
              };
              setDraggingPriceScale(true);
            }}
            onDoubleClick={(event) => {
              event.preventDefault();
              event.stopPropagation();
              lastTapRef.current = { kind: '', time: 0, y: 0 };
              resolvedActions.resetPriceScale?.();
            }}
          />

          <div className="asset-range-layer" data-asset-range-layer="" hidden>
            <div className="asset-range-selection" data-asset-range-selection="" hidden />
            <section
              className="asset-range-card"
              data-asset-range-card=""
              role="region"
              aria-label="区间统计"
              hidden
            />
          </div>

          <div className="asset-panel-controls" hidden={!vm.showPanelControls}>
            <details className="asset-panel-legacy" hidden>
              <summary>增加副图</summary>
              <div data-asset-panel-choices="">
                {vm.indicatorCatalog.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    data-asset-chart-action={`panel-add-${item.id}`}
                    disabled={vm.panels.includes(item.id)}
                    onClick={() => resolvedActions.addPanel?.(item.id)}
                  >
                    {item.name}
                  </button>
                ))}
              </div>
            </details>

            <div data-asset-indicator-strip="">
              <div className="asset-indicator-strip" role="toolbar" aria-label="副图指标开关">
                {stripItems.map((id) => {
                  const open = vm.panels.includes(id);
                  const name = vm.indicatorCatalog.find((item) => item.id === id)?.name || id;
                  return (
                    <button
                      key={id}
                      type="button"
                      className={`kline-btn${open ? ' active' : ''}`}
                      data-asset-chart-action={`panel-toggle-${id}`}
                      aria-pressed={open}
                      title={open ? `点击关闭 ${name} 副图` : `点击打开 ${name} 副图`}
                      onClick={() => resolvedActions.togglePanel?.(id)}
                    >
                      {name}
                    </button>
                  );
                })}
                <button
                  type="button"
                  className="kline-btn"
                  data-asset-chart-action="indicator-add"
                  aria-label="增加副图与管理指标"
                  title="增加副图与管理指标"
                  onClick={() =>
                    setIndicatorModal({ open: true, mode: 'add', anchor: vm.activePanel })
                  }
                >
                  <ShellIcon name="plus" className="rwb-chart-inline-icon" />
                </button>
                {vm.presets.length > 0 ? (
                  <>
                    <span className="asset-ind-strip-sep" aria-hidden="true" />
                    <div className="asset-ind-preset-quick" role="group" aria-label="快捷切换配置方案">
                      <button
                        type="button"
                        className={`kline-btn asset-ind-preset-pill${vm.activePresetId === 'default' ? ' is-active' : ''}`}
                        data-asset-chart-action="indicator-preset-default"
                        aria-pressed={vm.activePresetId === 'default'}
                        title="默认方案：成交量 / MACD"
                        onClick={() => resolvedActions.applyPreset?.('default')}
                      >
                        默认
                      </button>
                      {vm.presets.map((preset) => (
                        <button
                          key={preset.id}
                          type="button"
                          className={`kline-btn asset-ind-preset-pill${vm.activePresetId === preset.id ? ' is-active' : ''}`}
                          data-asset-chart-action={`indicator-preset-${preset.id}`}
                          aria-pressed={vm.activePresetId === preset.id}
                          title={`${preset.name}：${preset.panelsText}`}
                          onClick={() => resolvedActions.applyPreset?.(preset.id)}
                        >
                          {preset.name}
                        </button>
                      ))}
                    </div>
                  </>
                ) : null}
              </div>
            </div>

            <span className="asset-range-summary" data-asset-range-summary="">
              {vm.rangeSummary}
            </span>
          </div>
        </div>

        <AssetChipPanel
          chip={vm.chip}
          hidden={vm.hideChipPanel}
          chartLoadingEmpty={vm.chartLoadingEmpty}
          panelRef={chipPanelRef}
          canvasRef={chipCanvasRef}
          onSelectTab={(tab) => {
            resolvedActions.setChipTab?.(tab);
          }}
          onOpenSettings={() => setChipSettingsOpen(true)}
          onLoadChipInputs={() => {
            resolvedActions.loadChipInputs?.();
          }}
        />
      </div>

      <IndicatorManagerModal
        open={indicatorModal.open}
        mode={indicatorModal.mode}
        anchor={indicatorModal.anchor}
        panels={vm.panels}
        favorites={vm.favorites}
        indicatorSettings={vm.indicatorSettings}
        catalog={vm.indicatorCatalog}
        unavailableIndicators={vm.unavailableIndicators}
        indicatorRules={vm.indicatorRules}
        presets={vm.presets}
        activePresetId={vm.activePresetId}
        onClose={() => setIndicatorModal((prev) => ({ ...prev, open: false }))}
        onSave={(payload) => {
          resolvedActions.saveIndicatorPreferences?.(payload);
        }}
        onResetDefault={() => {
          resolvedActions.resetIndicatorsDefault?.();
        }}
        onApplyPreset={(presetId) => {
          resolvedActions.applyPreset?.(presetId);
        }}
        onSavePreset={(name, draft) => {
          resolvedActions.savePreset?.(name, draft);
        }}
        onReplacePanel={(anchorId, nextId, draft) => {
          resolvedActions.replacePanel?.(anchorId, nextId, draft);
        }}
        onValidateParameters={resolvedActions.validateIndicatorParameters}
      />

      <ChipSettingsModal
        open={chipSettingsOpen}
        settings={vm.chip.settings}
        agesMeta={vm.chip.agesMeta}
        onClose={() => setChipSettingsOpen(false)}
        onSave={(next) => resolvedActions.saveChipSettings?.(next)}
        onGetDefaults={resolvedActions.defaultChipSettings}
      />
    </section>
  );
}
