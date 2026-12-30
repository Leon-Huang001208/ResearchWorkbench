import React, { useEffect, useRef, useState } from 'react';
import { InlineTokenGlyph } from '../FinGPTRichComposer';
import { ShellIcon } from '../icons';
import type { CompareDimensionId, CompareWindowId, ReferencedTickerPayload } from '../fingpt-m2-types';

const WINDOW_OPTIONS: ReadonlyArray<{ id: CompareWindowId; label: string }> = [
  { id: '3m', label: '近3月' },
  { id: '6m', label: '近6月' },
  { id: '1y', label: '近1年' },
  { id: '3y', label: '近3年' },
];

const DIMENSION_OPTIONS: ReadonlyArray<{ id: CompareDimensionId; label: string }> = [
  { id: 'performance', label: '走势' },
  { id: 'profitability', label: '盈利' },
  { id: 'valuation', label: '估值' },
  { id: 'risk', label: '风险' },
];

export const DEFAULT_COMPARE_WINDOW: CompareWindowId = '1y';
export const DEFAULT_COMPARE_DIMENSIONS: CompareDimensionId[] = [
  'performance',
  'profitability',
  'valuation',
  'risk',
];

export function FinGPTCompareBar({
  tickers,
  windowId,
  dimensions,
  onSelectWindow,
  onToggleDimension,
  onAddTicker,
  onRemoveTicker,
}: {
  tickers: ReferencedTickerPayload[];
  windowId: CompareWindowId;
  dimensions: CompareDimensionId[];
  onSelectWindow: (next: CompareWindowId) => void;
  onToggleDimension: (dim: CompareDimensionId) => void;
  onAddTicker: () => void;
  onRemoveTicker: (symbol: string) => void;
}) {
  const [optsOpen, setOptsOpen] = useState(false);
  const optsWrapRef = useRef<HTMLDivElement | null>(null);
  const activeDims = new Set(dimensions);
  const canAddMore = tickers.length < 6;
  const activeWindowLabel = WINDOW_OPTIONS.find((w) => w.id === windowId)?.label || '近1年';
  const isCustomDims = dimensions.length > 0 && dimensions.length < DIMENSION_OPTIONS.length;

  useEffect(() => {
    if (!optsOpen) return;
    const onPointerDown = (ev: MouseEvent) => {
      if (optsWrapRef.current && !optsWrapRef.current.contains(ev.target as Node)) {
        setOptsOpen(false);
      }
    };
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === 'Escape') {
        ev.stopPropagation();
        setOptsOpen(false);
      }
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [optsOpen]);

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
        {canAddMore && (
          <button
            type="button"
            className={`fg-compare-add-btn${tickers.length >= 2 ? ' is-icon-only' : ''}`}
            data-compare-add-ticker="true"
            aria-label={tickers.length >= 2 ? '继续添加对比标的' : '添加对比标的'}
            data-tooltip={tickers.length >= 2 ? '继续添加标的（最多 6 只）' : undefined}
            onClick={onAddTicker}
          >
            <ShellIcon name="plus" />
            {tickers.length === 0 && <span>添加对比标的</span>}
            {tickers.length === 1 && <span>再选 1 只</span>}
          </button>
        )}
        {tickers.length === 0 && (
          <span className="fg-compare-hint" data-compare-hint="true">
            至少 2 只
          </span>
        )}
      </div>

      <div className="fg-compare-opts-wrap" ref={optsWrapRef} data-open={optsOpen ? 'true' : undefined}>
        <button
          type="button"
          className="fg-compare-opts-trigger"
          data-compare-opts-trigger="true"
          aria-haspopup="dialog"
          aria-expanded={optsOpen}
          aria-label="调整对比周期与维度"
          onClick={() => setOptsOpen((v) => !v)}
        >
          <span>{isCustomDims ? `${activeWindowLabel} · ${dimensions.length}项` : activeWindowLabel}</span>
          <ShellIcon name="chevronDown" className="ui-icon fg-compare-opts-chev" />
        </button>

        {optsOpen && (
          <div className="fg-compare-opts-pop" role="dialog" aria-label="对比口径选项" data-compare-opts-popover="true">
            <div className="fg-compare-opts-group">
              <span className="fg-compare-opts-heading">周期</span>
              <div className="fg-compare-windows" role="tablist" aria-label="对比时间窗口">
                {WINDOW_OPTIONS.map((opt) => {
                  const active = windowId === opt.id;
                  return (
                    <button
                      key={opt.id}
                      type="button"
                      role="tab"
                      aria-selected={active}
                      className={`fg-compare-win-tab${active ? ' is-active' : ''}`}
                      data-compare-window={opt.id}
                      onClick={() => onSelectWindow(opt.id)}
                    >
                      {opt.label}
                    </button>
                  );
                })}
              </div>
            </div>
            <div className="fg-compare-opts-group">
              <span className="fg-compare-opts-heading">维度</span>
              <div className="fg-compare-bar-dims" role="group" aria-label="对比分析维度">
                {DIMENSION_OPTIONS.map((dim) => {
                  const active = activeDims.has(dim.id);
                  return (
                    <button
                      key={dim.id}
                      type="button"
                      aria-pressed={active}
                      className={`fg-compare-dim-btn${active ? ' is-active' : ''}`}
                      data-compare-dim={dim.id}
                      onClick={() => onToggleDimension(dim.id)}
                    >
                      {active && <ShellIcon name="check" className="ui-icon fg-compare-dim-check" />}
                      <span>{dim.label}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
