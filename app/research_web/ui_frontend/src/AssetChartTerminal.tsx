import React, { Suspense, lazy, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react';
import { ChipSettingsModal, IndicatorManagerModal } from './AssetChartModals';
import { AssetChipPanel } from './AssetChipPanel';
import { AnnotatePopover, BenchmarkPickerPopover } from './asset_chart_parts/ChartPopovers';
import { ChartPanelControls, ChartPanelHeaders, ChartReadoutBar } from './asset_chart_parts/ChartSubpanels';
import {
  DEFAULT_CHART_VIEW_MODEL,
  MULTIDAY_OPTIONS,
  NOOP_SUBSCRIBE,
  clamp,
  type OpenPopoverKind,
} from './asset_chart_parts/chartDefaults';
import { useVisibilityRafBatcher } from './asset_chart_parts/visibilityRaf';
import { emitSelectToAsk } from './vibe/selectToAskBus';
import type { KlineAiDrawPayload, KlineAiLayerState } from './vibe/KlineAiDrawBar';
import type {
  AssetChartActions,
  AssetChartControllerBridge,
  AssetChartViewModel,
} from './workspace-types';

const LazyKlineAiDrawBar = lazy(() =>
  import('./vibe/KlineAiDrawBar').then((m) => ({ default: m.KlineAiDrawBar })),
);

export {
  buildAssetBootstrapUrl,
  buildColumnarPreviewUrl,
  fetchAssetBootstrap,
  fetchColumnarDatasetPreview,
  unpackColumnarPayload,
  type AssetBootstrapField,
  type AssetBootstrapPayload,
  type AssetBootstrapResult,
  type ColumnarDatasetPreviewResult,
  type ColumnarPayloadLike,
  type FetchAssetBootstrapOptions,
  type FetchColumnarPreviewOptions,
} from './asset_chart_parts/bootstrapClient';
export {
  createVisibilityRafBatcher,
  isDocumentHidden,
  useVisibilityRafBatcher,
  type VisibilityRafBatcher,
} from './asset_chart_parts/visibilityRaf';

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

export interface AssetChartTerminalProps {
  controller?: AssetChartControllerBridge | null;
  snapshot?: AssetChartViewModel | null;
  actions?: Partial<AssetChartActions>;
  symbol?: string;
}

export function AssetChartTerminal({
  controller = null,
  snapshot = null,
  actions: customActions,
  symbol = '',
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

  const resizerDragRef = useRef<{
    startY: number;
    startMain: number;
    usable: number;
    moved: boolean;
    latestRatio: number | null;
  } | null>(null);
  const priceScaleDragRef = useRef<{ startY: number; startScale: number; moved: boolean } | null>(null);
  const lastTapRef = useRef<{ kind: '' | 'main' | 'price'; time: number; y: number }>({ kind: '', time: 0, y: 0 });
  const klineOverlayStateRef = useRef<{
    payload: KlineAiDrawPayload | null;
    layers: KlineAiLayerState;
  } | null>(null);

  const getMainEChartsInstance = useCallback((): unknown => {
    const el = mainCanvasRef.current;
    if (!el || typeof globalThis === 'undefined') return null;
    const ec = (globalThis as { echarts?: { getInstanceByDom?: (dom: HTMLElement) => unknown } }).echarts;
    return ec?.getInstanceByDom?.(el) ?? null;
  }, []);

  const klineOverlayTimerRef = useRef<number | null>(null);

  const applyActiveKlineOverlay = useCallback(() => {
    const active = klineOverlayStateRef.current;
    const inst = getMainEChartsInstance();
    if (!inst) return;
    void import('./vibe/KlineAiDrawBar').then((mod) => {
      const latest = klineOverlayStateRef.current;
      const currentInst = getMainEChartsInstance();
      if (!currentInst) return;
      const dates = mod.extractXAxisDatesFromChart(currentInst);
      const overlay = mod.buildEChartsAiDrawOverlay(
        latest?.payload ?? null,
        latest?.layers ?? mod.DEFAULT_KLINE_AI_LAYERS,
        { xAxisDates: dates },
      );
      mod.applyOverlayToChartInstance(currentInst, overlay);
    });
  }, [getMainEChartsInstance]);

  const handleKlineOverlaysChange = useCallback(
    (payload: KlineAiDrawPayload | null, layers: KlineAiLayerState) => {
      klineOverlayStateRef.current = payload ? { payload, layers } : null;
      if (klineOverlayTimerRef.current !== null && typeof window !== 'undefined') {
        window.clearTimeout(klineOverlayTimerRef.current);
        klineOverlayTimerRef.current = null;
      }
      applyActiveKlineOverlay();
      if (payload && typeof window !== 'undefined') {
        klineOverlayTimerRef.current = window.setTimeout(() => {
          klineOverlayTimerRef.current = null;
          applyActiveKlineOverlay();
        }, 220);
      }
    },
    [applyActiveKlineOverlay],
  );

  useEffect(() => {
    return () => {
      if (klineOverlayTimerRef.current !== null && typeof window !== 'undefined') {
        window.clearTimeout(klineOverlayTimerRef.current);
        klineOverlayTimerRef.current = null;
      }
    };
  }, []);

  useEffect(() => {
    const active = klineOverlayStateRef.current;
    if (!active?.payload) return;
    const rafId =
      typeof requestAnimationFrame === 'function'
        ? requestAnimationFrame(() => {
            applyActiveKlineOverlay();
          })
        : 0;
    return () => {
      if (rafId && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(rafId);
    };
  }, [
    applyActiveKlineOverlay,
    vm.chartHeight,
    vm.layout.height,
    vm.chartDataset.visibleStart,
    vm.chartDataset.visibleEnd,
    vm.chartDataset.period,
    vm.chartDataset.adjustment,
    vm.chartDataset.overlay,
    symbol,
  ]);

  const handleAskFinGPTFromKline = useCallback(
    (prompt: string) => {
      emitSelectToAsk(
        {
          sourceModule: 'asset_f9',
          selectionKind: 'chart_range',
          label: symbol ? `${symbol} K 线结构标注` : 'K 线结构标注',
          symbol: symbol || undefined,
          presetIntent: 'custom',
          customQuestion: prompt,
        },
        { navigateToFinGPT: true },
      );
    },
    [symbol],
  );

  const resolvedActions = useMemo<Partial<AssetChartActions>>(
    () => ({
      ...(controller?.actions || {}),
      ...(customActions || {}),
    }),
    [controller, customActions],
  );

  // Batch high-frequency pointer drag & theme refresh callbacks onto rAF, paused while tab is hidden.
  const dragUpdateBatcher = useVisibilityRafBatcher<
    { kind: 'ratio'; value: number } | { kind: 'scale'; value: number }
  >((update) => {
    if (update.kind === 'ratio') {
      resolvedActions.setMainHeightRatio?.(update.value, false);
    } else {
      resolvedActions.setPriceScale?.(update.value);
    }
  });

  const themeRefreshBatcher = useVisibilityRafBatcher<void>(() => {
    controller?.refreshTheme?.();
  });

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

  useEffect(() => {
    if (!controller) return;
    controller.syncReactChipHost?.(chipCanvasRef.current, chipPanelRef.current);
  }, [controller, vm.hideChipPanel]);

  useEffect(() => {
    if (
      !controller?.refreshTheme ||
      typeof MutationObserver === 'undefined' ||
      typeof document === 'undefined' ||
      !document.documentElement
    ) {
      return;
    }
    const observer = new MutationObserver(() => {
      themeRefreshBatcher.schedule();
    });
    observer.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ['data-theme', 'data-theme-preset', 'data-market-color'],
    });
    return () => {
      observer.disconnect();
      themeRefreshBatcher.cancel();
    };
  }, [controller, themeRefreshBatcher]);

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
        dragUpdateBatcher.schedule({ kind: 'ratio', value: nextRatio });
      } else if (priceScaleDragRef.current) {
        const drag = priceScaleDragRef.current;
        const dy = y - drag.startY;
        if (!drag.moved && Math.abs(dy) < 2) return;
        drag.moved = true;
        event.preventDefault?.();
        const nextScale = clamp(drag.startScale * Math.exp(-dy / 160), 0.3, 4);
        dragUpdateBatcher.schedule({ kind: 'scale', value: nextScale });
      }
    };
    const onPointerEnd = () => {
      dragUpdateBatcher.flush();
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
      dragUpdateBatcher.cancel();
      window.removeEventListener('pointermove', onPointerMove);
      window.removeEventListener('pointerup', onPointerEnd);
      window.removeEventListener('pointercancel', onPointerEnd);
      window.removeEventListener('blur', onPointerEnd);
    };
  }, [draggingResizer, draggingPriceScale, resolvedActions, dragUpdateBatcher]);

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

      <ChartReadoutBar readout={vm.readout} />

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

          <ChartPanelHeaders
            panels={vm.panels}
            panelHeaders={vm.panelHeaders}
            isTimeshare={vm.isTimeshare}
            chartLoadingEmpty={vm.chartLoadingEmpty}
            onOpenReplaceModal={(panelId) =>
              setIndicatorModal({ open: true, mode: 'replace', anchor: panelId })
            }
            onRemovePanel={(panelId) => resolvedActions.removePanel?.(panelId)}
          />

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

          <ChartPanelControls
            vm={vm}
            stripItems={stripItems}
            resolvedActions={resolvedActions}
            onOpenAddModal={() =>
              setIndicatorModal({ open: true, mode: 'add', anchor: vm.activePanel })
            }
          />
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

      {symbol ? (
        <Suspense fallback={null}>
          <LazyKlineAiDrawBar
            symbol={symbol}
            chartInstance={getMainEChartsInstance()}
            onOverlaysChange={handleKlineOverlaysChange}
            onAskFinGPT={handleAskFinGPTFromKline}
          />
        </Suspense>
      ) : null}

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
