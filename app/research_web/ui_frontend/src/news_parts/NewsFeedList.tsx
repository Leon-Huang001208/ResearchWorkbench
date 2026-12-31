import React from 'react';
import { Button, StateView } from '../components';
import { VirtualList } from '../components/VirtualList';
import type { NewsFeedVirtualRow } from './newsBuckets';
import type { NewsCenterEvent } from './newsTypes';

export interface NewsFeedListProps {
  rows: readonly NewsFeedVirtualRow[];
  totalFiltered: number;
  visibleLimit: number;
  renderEventCard: (ev: NewsCenterEvent) => React.ReactNode;
  onLoadMore: () => void;
  onResetFilters: () => void;
}

export function NewsFeedList({
  rows,
  totalFiltered,
  visibleLimit,
  renderEventCard,
  onLoadMore,
  onResetFilters,
}: NewsFeedListProps) {
  if (rows.length === 0) {
    return (
      <StateView
        variant="empty"
        title="暂无匹配的资讯"
        action={
          <Button
            variant="secondary"
            size="sm"
            data-discovery-filter-reset=""
            onClick={onResetFilters}
          >
            重置筛选
          </Button>
        }
      >
        <p>尝试更换关键词，或切换分类查看全部实时资讯。</p>
      </StateView>
    );
  }

  // FakeDOM-safe fallback: VirtualList transparently renders passthrough when <= threshold (80)
  // and switches to windowed spacer scrolling when long feeds exceed 80 items.
  const canVirtualize = typeof window !== 'undefined' && typeof document !== 'undefined';

  return (
    <div className="rwb-news-feed">
      {canVirtualize ? (
        <VirtualList
          items={rows}
          getKey={(row) => row.key}
          estimatedItemHeight={108}
          viewportHeight={720}
          overscan={8}
          threshold={80}
          renderItem={(row) =>
            row.kind === 'divider' ? (
              <div className="rwb-nc-day-divider">{row.label}</div>
            ) : (
              renderEventCard(row.event)
            )
          }
        />
      ) : (
        rows.map((row) =>
          row.kind === 'divider' ? (
            <div key={row.key} className="rwb-nc-day-divider">
              {row.label}
            </div>
          ) : (
            <React.Fragment key={row.key}>{renderEventCard(row.event)}</React.Fragment>
          ),
        )
      )}

      {totalFiltered > visibleLimit ? (
        <button type="button" className="rwb-nc-load-more" onClick={onLoadMore}>
          加载更多（剩 {totalFiltered - visibleLimit} 条）
        </button>
      ) : null}
    </div>
  );
}
