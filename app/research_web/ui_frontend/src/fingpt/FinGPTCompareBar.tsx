import React from 'react';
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
  const activeDims = new Set(dimensions);
  const canAddMore = tickers.length < 6;
  const needMoreCount = Math.max(0, 2 - tickers.length);

  return (
    <div className="fg-compare-bar" data-compare-bar="true" role="region" aria-label="横向对比配置">
      <div className="fg-compare-bar-top">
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
                <span className="fg-compare-target" data-compare-target={item.symbol}>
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
              className="fg-compare-add-btn"
              data-compare-add-ticker="true"
              onClick={onAddTicker}
            >
              <ShellIcon name="plus" />
              <span>{tickers.length === 0 ? '添加对比标的' : '添加标的'}</span>
            </button>
          )}
          {needMoreCount > 0 && (
            <span className="fg-compare-hint" data-compare-hint="true">
              {tickers.length === 0 ? '至少选 2 只标的，自动并行对齐行情与财报' : '再选 1 只即可启动同口径对比'}
            </span>
          )}
        </div>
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
      <div className="fg-compare-bar-dims" role="group" aria-label="对比分析维度">
        <span className="fg-compare-dims-label">维度</span>
        {DIMENSION_OPTIONS.map((dim, idx) => {
          const active = activeDims.has(dim.id);
          return (
            <React.Fragment key={dim.id}>
              {idx > 0 && (
                <span className="fg-compare-dim-sep" aria-hidden="true">
                  ·
                </span>
              )}
              <button
                type="button"
                aria-pressed={active}
                className={`fg-compare-dim-btn${active ? ' is-active' : ''}`}
                data-compare-dim={dim.id}
                onClick={() => onToggleDimension(dim.id)}
              >
                {dim.label}
              </button>
            </React.Fragment>
          );
        })}
      </div>
    </div>
  );
}
