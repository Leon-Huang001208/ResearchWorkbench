import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';

export interface VirtualWindowRange {
  startIndex: number;
  endIndex: number;
  topSpacer: number;
  bottomSpacer: number;
  totalHeight: number;
}

export interface ComputeVirtualWindowParams {
  totalCount: number;
  scrollTop: number;
  viewportHeight: number;
  itemHeight: number;
  overscan: number;
}

export function computeVirtualWindow({
  totalCount,
  scrollTop,
  viewportHeight,
  itemHeight,
  overscan,
}: ComputeVirtualWindowParams): VirtualWindowRange {
  if (totalCount <= 0) {
    return {
      startIndex: 0,
      endIndex: 0,
      topSpacer: 0,
      bottomSpacer: 0,
      totalHeight: 0,
    };
  }
  const safeItemHeight = Math.max(1, Math.floor(itemHeight));
  const safeViewportHeight = Math.max(safeItemHeight, Math.floor(viewportHeight));
  const safeOverscan = Math.max(0, Math.floor(overscan));
  const totalHeight = totalCount * safeItemHeight;
  const maxScrollTop = Math.max(0, totalHeight - safeViewportHeight);
  const clampedScrollTop = Math.min(Math.max(0, scrollTop), maxScrollTop);

  const visibleStart = Math.floor(clampedScrollTop / safeItemHeight);
  const visibleCount = Math.ceil(safeViewportHeight / safeItemHeight);
  const startIndex = Math.max(0, visibleStart - safeOverscan);
  const endIndex = Math.min(totalCount, visibleStart + visibleCount + safeOverscan);
  const topSpacer = startIndex * safeItemHeight;
  const bottomSpacer = Math.max(0, (totalCount - endIndex) * safeItemHeight);

  return {
    startIndex,
    endIndex,
    topSpacer,
    bottomSpacer,
    totalHeight,
  };
}

export interface VirtualListProps<T> {
  items: readonly T[];
  renderItem: (item: T, index: number) => React.ReactNode;
  getKey?: (item: T, index: number) => React.Key;
  /** Estimated or fixed row height in CSS pixels (numeric). */
  estimatedItemHeight?: number;
  /** Viewport height in CSS pixels when virtualized. */
  viewportHeight?: number;
  /** Extra rows rendered above and below the visible viewport. */
  overscan?: number;
  /** Only activate windowing when items.length strictly exceeds this threshold. */
  threshold?: number;
  className?: string;
  innerClassName?: string;
  role?: string;
  ariaLabel?: string;
  /** Optional hook to observe rendered window bounds. */
  onRangeChange?: (range: VirtualWindowRange) => void;
}

const DEFAULT_ITEM_HEIGHT = 96;
const DEFAULT_VIEWPORT_HEIGHT = 640;
const DEFAULT_OVERSCAN = 6;
const DEFAULT_THRESHOLD = 80;

/**
 * Zero-dependency windowed list component.
 * - When `items.length <= threshold` (default 80), renders all items transparently
 *   in normal document flow with zero scroll trapping.
 * - When `items.length > threshold`, renders only the visible slice + overscan
 *   using flow-preserving top/bottom spacers so variable-height cards never overlap.
 */
export function VirtualList<T>({
  items,
  renderItem,
  getKey,
  estimatedItemHeight = DEFAULT_ITEM_HEIGHT,
  viewportHeight = DEFAULT_VIEWPORT_HEIGHT,
  overscan = DEFAULT_OVERSCAN,
  threshold = DEFAULT_THRESHOLD,
  className,
  innerClassName,
  role,
  ariaLabel,
  onRangeChange,
}: VirtualListProps<T>) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [scrollTop, setScrollTop] = useState(0);
  const [measuredViewportHeight, setMeasuredViewportHeight] = useState<number>(viewportHeight);

  const shouldVirtualize = items.length > threshold;

  useEffect(() => {
    setMeasuredViewportHeight(viewportHeight);
  }, [viewportHeight]);

  useEffect(() => {
    if (!shouldVirtualize) {
      if (scrollTop !== 0) setScrollTop(0);
      return;
    }
    const el = containerRef.current;
    if (!el) return;
    if (el.clientHeight > 0 && el.clientHeight !== measuredViewportHeight) {
      setMeasuredViewportHeight(el.clientHeight);
    }
    const maxScroll = Math.max(0, items.length * Math.max(1, estimatedItemHeight) - viewportHeight);
    if (scrollTop > maxScroll) {
      setScrollTop(maxScroll);
    }
  }, [shouldVirtualize, items.length, estimatedItemHeight, viewportHeight, scrollTop, measuredViewportHeight]);

  const handleScroll = useCallback((event: React.UIEvent<HTMLDivElement>) => {
    const target = event.currentTarget;
    const nextTop = Number.isFinite(target.scrollTop) ? Math.max(0, target.scrollTop) : 0;
    setScrollTop(nextTop);
    if (target.clientHeight > 0) {
      setMeasuredViewportHeight(target.clientHeight);
    }
  }, []);

  const windowRange = useMemo<VirtualWindowRange>(() => {
    if (!shouldVirtualize) {
      return {
        startIndex: 0,
        endIndex: items.length,
        topSpacer: 0,
        bottomSpacer: 0,
        totalHeight: items.length * Math.max(1, Math.floor(estimatedItemHeight)),
      };
    }
    return computeVirtualWindow({
      totalCount: items.length,
      scrollTop,
      viewportHeight: measuredViewportHeight || viewportHeight,
      itemHeight: estimatedItemHeight,
      overscan,
    });
  }, [shouldVirtualize, items.length, scrollTop, measuredViewportHeight, viewportHeight, estimatedItemHeight, overscan]);

  useEffect(() => {
    onRangeChange?.(windowRange);
  }, [onRangeChange, windowRange]);

  if (!shouldVirtualize) {
    return (
      <div
        className={className}
        role={role}
        aria-label={ariaLabel}
        data-virtual-list="passthrough"
        data-virtual-total={items.length}
        data-virtual-rendered={items.length}
        data-virtual-threshold={threshold}
      >
        {items.map((item, idx) => (
          <React.Fragment key={getKey ? getKey(item, idx) : idx}>
            {renderItem(item, idx)}
          </React.Fragment>
        ))}
      </div>
    );
  }

  const visibleSlice = items.slice(windowRange.startIndex, windowRange.endIndex);

  return (
    <div
      ref={containerRef}
      className={className}
      role={role}
      aria-label={ariaLabel}
      data-virtual-list="virtualized"
      data-virtual-total={items.length}
      data-virtual-rendered={visibleSlice.length}
      data-virtual-start={windowRange.startIndex}
      data-virtual-end={windowRange.endIndex}
      data-virtual-threshold={threshold}
      style={{
        overflowY: 'auto',
        maxHeight: viewportHeight,
        position: 'relative',
      }}
      onScroll={handleScroll}
    >
      {windowRange.topSpacer > 0 ? (
        <div
          aria-hidden="true"
          data-virtual-spacer="top"
          style={{ height: windowRange.topSpacer }}
        />
      ) : null}
      <div className={innerClassName} data-virtual-window="true">
        {visibleSlice.map((item, offset) => {
          const realIndex = windowRange.startIndex + offset;
          return (
            <React.Fragment key={getKey ? getKey(item, realIndex) : realIndex}>
              {renderItem(item, realIndex)}
            </React.Fragment>
          );
        })}
      </div>
      {windowRange.bottomSpacer > 0 ? (
        <div
          aria-hidden="true"
          data-virtual-spacer="bottom"
          style={{ height: windowRange.bottomSpacer }}
        />
      ) : null}
    </div>
  );
}
