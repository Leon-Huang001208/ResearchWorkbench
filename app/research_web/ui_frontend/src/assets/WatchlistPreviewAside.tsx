import React from 'react';
import { WatchlistDayRange, WatchlistMiniChart } from './WatchlistMiniChart';
import type { PreviewKlineBar, WatchlistLiveItem } from './asset-workspace-helpers';

export function WatchlistPreviewAside({
  activePreviewItem,
  activePreviewBars,
  onOpenDetail,
}: {
  activePreviewItem: WatchlistLiveItem | null;
  activePreviewBars: PreviewKlineBar[];
  onOpenDetail: (symbol: string) => void;
}) {
  return (
    <aside className="asset-wl-preview" aria-label="选中标的走势预览">
      {activePreviewItem ? (
        <>
          <div className="asset-wl-preview-head">
            <div>
              <strong>{activePreviewItem.name}</strong>
              <span className="asset-recent-code">{activePreviewItem.symbol}</span>
              {/\.(HK|US)$/.test(activePreviewItem.symbol) ? (
                <span className="asset-recent-code">
                  {activePreviewItem.symbol.endsWith('.HK') ? '港股' : '美股'} · 日线{' '}
                  {activePreviewBars.at(-1)?.date || '暂无日期'}
                </span>
              ) : null}
            </div>
            <button
              type="button"
              className="asset-rail-link"
              aria-label={`进入 ${activePreviewItem.name} 详情`}
              disabled={Boolean(activePreviewItem.navigationUnavailable)}
              title={activePreviewItem.navigationUnavailable}
              onClick={() => onOpenDetail(activePreviewItem.symbol)}
            >
              详情 ↗
            </button>
          </div>
          <div className="asset-wl-preview-price">
            <strong
              className={`asset-rail-price${activePreviewItem.tone && activePreviewItem.tone !== 'flat' ? ` tone-${activePreviewItem.tone}` : ''}`}
            >
              {activePreviewItem.price || '—'}
            </strong>
            <span
              className={`asset-rail-delta${activePreviewItem.tone && activePreviewItem.tone !== 'flat' ? ` tone-${activePreviewItem.tone}` : ''}`}
            >
              {activePreviewItem.change || ''} {activePreviewItem.changePct || ''}
            </span>
          </div>
          <WatchlistDayRange
            low={activePreviewItem.low}
            high={activePreviewItem.high}
            open={activePreviewItem.open}
            price={activePreviewItem.price}
            tone={activePreviewItem.tone}
          />
          <WatchlistMiniChart bars={activePreviewBars} tone={activePreviewItem.tone} />
          <div className="asset-rail-kv asset-wl-preview-kv">
            <div className="asset-rail-kv-row">
              <span className="asset-rail-k">今开</span>
              <strong className="asset-rail-v">{activePreviewItem.open || '—'}</strong>
            </div>
            <div className="asset-rail-kv-row">
              <span className="asset-rail-k">昨收</span>
              <strong className="asset-rail-v">{activePreviewItem.yclose || '—'}</strong>
            </div>
            <div className="asset-rail-kv-row">
              <span className="asset-rail-k">最高</span>
              <strong className="asset-rail-v">{activePreviewItem.high || '—'}</strong>
            </div>
            <div className="asset-rail-kv-row">
              <span className="asset-rail-k">最低</span>
              <strong className="asset-rail-v">{activePreviewItem.low || '—'}</strong>
            </div>
            <div className="asset-rail-kv-row">
              <span className="asset-rail-k">成交量</span>
              <strong className="asset-rail-v">{activePreviewItem.volume || '—'}</strong>
            </div>
            <div className="asset-rail-kv-row">
              <span className="asset-rail-k">成交额</span>
              <strong className="asset-rail-v">{activePreviewItem.amount || '—'}</strong>
            </div>
            <div className="asset-rail-kv-row">
              <span className="asset-rail-k">振幅</span>
              <strong className="asset-rail-v">{activePreviewItem.amplitude || '—'}</strong>
            </div>
          </div>
        </>
      ) : (
        <div className="asset-wl-preview-empty">
          点击任意标的查看行情与走势，双击进入 K 线与深研页
        </div>
      )}
    </aside>
  );
}
