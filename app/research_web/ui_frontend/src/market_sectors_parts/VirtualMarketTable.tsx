import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { computeVirtualWindow, type VirtualWindowRange } from '../components/VirtualList';

export interface VirtualMarketTableProps<T> {
  items: readonly T[];
  colCount: number;
  ariaLabel: string;
  thead: React.ReactNode;
  renderRow: (item: T, index: number) => React.ReactNode;
  getKey: (item: T, index: number) => React.Key;
  estimatedRowHeight?: number;
  viewportHeight?: number;
  overscan?: number;
  threshold?: number;
  dataAttr?: Record<string, string>;
}

/**
 * Windowed table wrapper powered by `computeVirtualWindow` from `VirtualList`.
 * - For normal sizes (`items.length <= threshold`), renders in transparent passthrough
 *   flow so SSR, FakeDOM, and standard browser tests observe zero scroll trapping.
 * - For large market/sector tables (`items.length > threshold`), renders only the
 *   visible window plus valid `<tr>` spacers inside `<tbody>` while keeping `<thead>` sticky.
 */
export function VirtualMarketTable<T>({
  items,
  colCount,
  ariaLabel,
  thead,
  renderRow,
  getKey,
  estimatedRowHeight = 36,
  viewportHeight = 560,
  overscan = 8,
  threshold = 60,
  dataAttr,
}: VirtualMarketTableProps<T>) {
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const [scrollTop, setScrollTop] = useState(0);
  const [measuredHeight, setMeasuredHeight] = useState(viewportHeight);

  const shouldVirtualize = items.length > threshold;

  useEffect(() => {
    setMeasuredHeight(viewportHeight);
  }, [viewportHeight]);

  useEffect(() => {
    if (!shouldVirtualize) {
      if (scrollTop !== 0) setScrollTop(0);
      return;
    }
    const el = wrapRef.current;
    if (el && el.clientHeight > 0 && el.clientHeight !== measuredHeight) {
      setMeasuredHeight(el.clientHeight);
    }
    const maxScroll = Math.max(0, items.length * Math.max(1, estimatedRowHeight) - viewportHeight);
    if (scrollTop > maxScroll) setScrollTop(maxScroll);
  }, [shouldVirtualize, items.length, estimatedRowHeight, viewportHeight, scrollTop, measuredHeight]);

  const handleScroll = useCallback((event: React.UIEvent<HTMLDivElement>) => {
    const target = event.currentTarget;
    const nextTop = Number.isFinite(target.scrollTop) ? Math.max(0, target.scrollTop) : 0;
    setScrollTop(nextTop);
    if (target.clientHeight > 0) setMeasuredHeight(target.clientHeight);
  }, []);

  const range = useMemo<VirtualWindowRange>(() => {
    if (!shouldVirtualize) {
      return {
        startIndex: 0,
        endIndex: items.length,
        topSpacer: 0,
        bottomSpacer: 0,
        totalHeight: items.length * Math.max(1, Math.floor(estimatedRowHeight)),
      };
    }
    return computeVirtualWindow({
      totalCount: items.length,
      scrollTop,
      viewportHeight: measuredHeight || viewportHeight,
      itemHeight: estimatedRowHeight,
      overscan,
    });
  }, [shouldVirtualize, items.length, scrollTop, measuredHeight, viewportHeight, estimatedRowHeight, overscan]);

  const visibleSlice = shouldVirtualize ? items.slice(range.startIndex, range.endIndex) : items;

  return (
    <div
      ref={wrapRef}
      className="rwb-mkt-table-wrap"
      tabIndex={0}
      role="region"
      aria-label={ariaLabel}
      data-virtual-list={shouldVirtualize ? 'virtualized' : 'passthrough'}
      data-virtual-total={items.length}
      data-virtual-rendered={visibleSlice.length}
      data-virtual-start={range.startIndex}
      data-virtual-end={range.endIndex}
      data-virtual-threshold={threshold}
      style={shouldVirtualize ? { overflowY: 'auto', maxHeight: viewportHeight } : undefined}
      onScroll={shouldVirtualize ? handleScroll : undefined}
      {...dataAttr}
    >
      <table className="rwb-mkt-table">
        <thead>{thead}</thead>
        <tbody>
          {shouldVirtualize && range.topSpacer > 0 ? (
            <tr aria-hidden="true" data-virtual-spacer="top">
              <td colSpan={colCount} style={{ height: range.topSpacer, padding: 0, border: 0 }} />
            </tr>
          ) : null}
          {visibleSlice.map((item, offset) => {
            const realIndex = shouldVirtualize ? range.startIndex + offset : offset;
            return (
              <React.Fragment key={getKey(item, realIndex)}>
                {renderRow(item, realIndex)}
              </React.Fragment>
            );
          })}
          {shouldVirtualize && range.bottomSpacer > 0 ? (
            <tr aria-hidden="true" data-virtual-spacer="bottom">
              <td colSpan={colCount} style={{ height: range.bottomSpacer, padding: 0, border: 0 }} />
            </tr>
          ) : null}
        </tbody>
      </table>
    </div>
  );
}
