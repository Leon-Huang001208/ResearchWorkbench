import React from 'react';
import { Button, StateView } from '../../components';
import { ShellIcon } from '../../icons';
import { NOTABLE_SUB_CATEGORIES } from './helpers';
import type { CalendarDaySummary, CalendarFeedItem, CalendarTabId } from './types';

function renderMetricCell(item: CalendarFeedItem) {
  const normCat = item.category === 'exchange' ? 'holidays' : item.category;
  if (normCat === 'macro') {
    const dir = item.surprise_direction || 'pending';
    const toneCls =
      dir === 'up'
        ? 'is-up'
        : dir === 'down'
          ? 'is-down'
          : item.actual
            ? 'is-flat'
            : 'is-pending';
    const primaryText = item.actual || item.imminent_label || '待公布';
    const secondaryText = item.forecast
      ? `预期 ${item.forecast}`
      : item.previous
        ? `前值 ${item.previous}`
        : '';
    return (
      <div className="rwb-cal2-metric">
        <span className={`rwb-cal2-metric-main ${toneCls}${item.imminent_label ? ' is-imminent' : ''}`}>
          {primaryText}
        </span>
        {secondaryText ? <span className="rwb-cal2-metric-sub">{secondaryText}</span> : null}
      </div>
    );
  }
  if (normCat === 'holidays') {
    return (
      <div className="rwb-cal2-metric">
        <span className="rwb-cal2-metric-hol">{item.metric_primary || item.holiday_badge || item.time_label}</span>
        {item.metric_secondary ? <span className="rwb-cal2-metric-sub">{item.metric_secondary}</span> : null}
      </div>
    );
  }
  const displaySymbol = item.stock_code || item.logic_entity_symbol || '';
  if (displaySymbol) {
    return (
      <div className="rwb-cal2-metric">
        <a
          href={`#/assets?asset=${encodeURIComponent(displaySymbol)}`}
          className="rwb-cal2-ticker-link"
          onClick={(e) => e.stopPropagation()}
          data-tooltip={`进入 ${displaySymbol} F9 深度终端`}
        >
          {displaySymbol}
        </a>
        {item.metric_secondary ? <span className="rwb-cal2-metric-sub">{item.metric_secondary}</span> : null}
      </div>
    );
  }
  return (
    <div className="rwb-cal2-metric">
      <span className="rwb-cal2-metric-tag">{item.sector_tag || item.metric_primary || ''}</span>
    </div>
  );
}

export interface CalendarEventTableProps {
  loading: boolean;
  hasFeed: boolean;
  today: string | undefined;
  activeTab: CalendarTabId;
  selectedDay: string | null;
  keyword: string;
  hasActiveFilters: boolean;
  groupedByDate: Array<[string, CalendarFeedItem[]]>;
  dayMetaByDate: Map<string, CalendarDaySummary>;
  expandedPastDays: Record<string, boolean>;
  selectedItemId: string | null;
  isBookmarked: (item: CalendarFeedItem) => boolean;
  onResetFilters: () => void;
  onTogglePastDay: (dayIso: string) => void;
  onSelectItem: (item: CalendarFeedItem, isCurrentlySelected: boolean) => void;
  onToggleBookmark: (item: CalendarFeedItem) => void;
}

export function CalendarEventTable({
  loading,
  hasFeed,
  today,
  activeTab,
  selectedDay,
  keyword,
  hasActiveFilters,
  groupedByDate,
  dayMetaByDate,
  expandedPastDays,
  selectedItemId,
  isBookmarked,
  onResetFilters,
  onTogglePastDay,
  onSelectItem,
  onToggleBookmark,
}: CalendarEventTableProps) {
  if (loading && !hasFeed) {
    return (
      <div className="rwb-cal2-skel" role="status" aria-label="正在加载财经日历">
        <div className="rwb-skel-table">
          {[0, 1, 2, 3, 4, 5].map((idx) => (
            <div key={idx} className="rwb-skel-table-row">
              <span className="rwb-skel-bar is-col-sm" />
              <span className="rwb-skel-bar is-col-sm" />
              <span className={`rwb-skel-bar is-col-lg is-w${(idx % 3) + 1}`} />
              <span className="rwb-skel-bar is-col-md" />
            </div>
          ))}
        </div>
      </div>
    );
  }

  if (groupedByDate.length === 0) {
    return (
      <StateView
        variant="empty"
        title="当前筛选条件下暂无日程"
        action={
          hasActiveFilters ? (
            <Button size="sm" variant="secondary" onClick={onResetFilters}>
              重置筛选
            </Button>
          ) : undefined
        }
      >
        <p>可切换「周 / 月」区间或重置筛选条件浏览更多财经与市场日程。</p>
      </StateView>
    );
  }

  return (
    <div className="rwb-cal2-table-scroll">
      <table className="rwb-cal-table rwb-cal2-table" data-no-sort="true">
        {activeTab === 'macro' ? (
          <>
            <colgroup>
              <col className="col-time" />
              <col className="col-region" />
              <col />
              <col className="col-num" />
              <col className="col-num" />
              <col className="col-num" />
              <col className="col-bm" />
            </colgroup>
            <thead>
              <tr>
                <th>时间</th>
                <th>地区</th>
                <th>经济指标</th>
                <th className="is-num">前值</th>
                <th className="is-num">预期</th>
                <th className="is-num">公布</th>
                <th />
              </tr>
            </thead>
          </>
        ) : (
          <colgroup>
            <col className="col-time" />
            <col className="col-kind" />
            <col />
            <col className="col-metric" />
            <col className="col-bm" />
          </colgroup>
        )}
        <tbody>
          {groupedByDate.map(([dayIso, dayItems]) => {
            const meta = dayMetaByDate.get(dayIso);
            const isPastDay =
              !selectedDay &&
              !keyword.trim() &&
              activeTab !== 'holidays' &&
              Boolean(today) &&
              dayIso < (today || '');
            const isToday = dayIso === today;
            const isCollapsed = isPastDay && !expandedPastDays[dayIso];
            const highInDay = dayItems.filter((x) => x.importance === 'high').length;
            const holdInDay = dayItems.filter((x) => x.is_holding).length;
            const colSpan = activeTab === 'macro' ? 7 : 5;
            return (
              <React.Fragment key={dayIso}>
                {!selectedDay ? (
                  <tr
                    className={`rwb-cal2-dgrp${isPastDay ? ' is-collapsible' : ''}${isToday ? ' is-today' : ''}`}
                    onClick={isPastDay ? () => onTogglePastDay(dayIso) : undefined}
                  >
                    <td colSpan={colSpan}>
                      <div className="rwb-cal2-dgrp-inner">
                        <span className="rwb-cal2-dgrp-left">
                          <span>
                            {dayIso}
                            {meta?.weekday ? ` · ${meta.weekday}` : ''}
                            {isToday ? ' · 今日' : ''}
                          </span>
                          {isPastDay ? <span className="rwb-cal2-past-tag">已过</span> : null}
                          {meta?.holiday_badge ? (
                            <span className="rwb-cal2-hol-tag">{meta.holiday_badge}</span>
                          ) : null}
                        </span>
                        <span className="rwb-cal2-dgrp-right">
                          <span>
                            {dayItems.length} 项
                            {holdInDay > 0 ? ` · 持仓 ${holdInDay}` : ''}
                            {highInDay > 0 ? ` · 重磅 ${highInDay}` : ''}
                          </span>
                          {isPastDay ? (
                            <span className="rwb-cal2-dgrp-act">{isCollapsed ? '展开' : '收起'}</span>
                          ) : null}
                        </span>
                      </div>
                    </td>
                  </tr>
                ) : null}

                {!isCollapsed
                  ? dayItems.map((item) => {
                      const isSelected = selectedItemId === item.id;
                      const saved = isBookmarked(item);
                      const dir = item.surprise_direction || 'pending';
                      const actTone =
                        dir === 'up'
                          ? 'is-up'
                          : dir === 'down'
                            ? 'is-down'
                            : item.actual
                              ? 'is-flat'
                              : 'is-pending';
                      if (activeTab === 'macro') {
                        return (
                          <tr
                            key={item.id}
                            className={`rwb-cal2-row${isSelected ? ' is-selected' : ''}`}
                            onClick={() => onSelectItem(item, isSelected)}
                          >
                            <td className="rwb-cal2-time">{item.time_label}</td>
                            <td className="rwb-cal2-kind">{item.region_label}</td>
                            <td className="rwb-cal2-title-cell">
                              <div className="rwb-cal2-title" data-tooltip={item.title}>
                                {item.title}
                              </div>
                              {item.sub_category === '央行与流动性' ? (
                                <div className="rwb-cal2-subline">
                                  <span className="rwb-cal2-tag is-mech">央行与流动性</span>
                                </div>
                              ) : null}
                            </td>
                            <td className="is-num is-muted">{item.previous || '—'}</td>
                            <td className="is-num is-muted">{item.forecast || '—'}</td>
                            <td className={`is-num rwb-cal2-act ${actTone}`}>
                              {item.actual || item.imminent_label || '—'}
                            </td>
                            <td className="rwb-cal2-bm-cell">
                              <button
                                type="button"
                                className={`rwb-cal2-bm-btn${saved ? ' is-saved' : ''}`}
                                aria-label={saved ? '取消收藏' : '加入收藏'}
                                data-tooltip={saved ? '取消收藏' : '加入自选收藏'}
                                onClick={(e) => {
                                  e.stopPropagation();
                                  onToggleBookmark(item);
                                }}
                              >
                                <ShellIcon name={saved ? 'bookmarkFilled' : 'bookmark'} />
                              </button>
                            </td>
                          </tr>
                        );
                      }

                      const normCat = item.category === 'exchange' ? 'holidays' : item.category;
                      const kindLabel = item.is_logic_node
                        ? '逻辑节点'
                        : item.kind_badge || item.category_label;
                      const showSubTag =
                        Boolean(item.sub_category) &&
                        NOTABLE_SUB_CATEGORIES.has(item.sub_category || '') &&
                        item.sub_category !== kindLabel;
                      return (
                        <tr
                          key={item.id}
                          className={`rwb-cal2-row${isSelected ? ' is-selected' : ''}`}
                          onClick={() => onSelectItem(item, isSelected)}
                        >
                          <td className="rwb-cal2-time">{item.time_label}</td>
                          <td className="rwb-cal2-kind">{kindLabel}</td>
                          <td className="rwb-cal2-title-cell">
                            <div className="rwb-cal2-title" data-tooltip={item.title}>
                              {item.title}
                            </div>
                            <div className="rwb-cal2-subline">
                              <span>{item.region_label}</span>
                              {item.is_holding ? (
                                <span className="rwb-cal2-tag is-hold" data-cal-badge="holding">
                                  持仓
                                </span>
                              ) : null}
                              {item.is_logic_node ? (
                                <span className="rwb-cal2-tag is-logic" data-cal-badge="logic-node">
                                  逻辑节点
                                </span>
                              ) : null}
                              {item.is_logic_node && item.logic_theme_name ? (
                                <span
                                  className="rwb-cal2-theme-hint"
                                  data-tooltip={`主线：${item.logic_theme_name}`}
                                >
                                  {item.logic_theme_name}
                                </span>
                              ) : null}
                              {item.is_watchlist ? (
                                <span className="rwb-cal2-tag is-wl" data-cal-badge="watchlist">
                                  自选
                                </span>
                              ) : null}
                              {showSubTag ? (
                                <span className="rwb-cal2-tag is-mech">{item.sub_category}</span>
                              ) : null}
                              {item.importance === 'high' && normCat !== 'holidays' && !item.is_holding ? (
                                <span className="rwb-cal2-tag is-imp">重磅</span>
                              ) : null}
                              {item.is_custom ? <span className="rwb-cal2-tag is-wl">自建</span> : null}
                            </div>
                          </td>
                          <td className="rwb-cal2-metric-cell">{renderMetricCell(item)}</td>
                          <td className="rwb-cal2-bm-cell">
                            <button
                              type="button"
                              className={`rwb-cal2-bm-btn${saved ? ' is-saved' : ''}`}
                              aria-label={saved ? '取消收藏' : '加入收藏'}
                              data-tooltip={saved ? '取消收藏' : '加入自选收藏'}
                              onClick={(e) => {
                                e.stopPropagation();
                                onToggleBookmark(item);
                              }}
                            >
                              <ShellIcon name={saved ? 'bookmarkFilled' : 'bookmark'} />
                            </button>
                          </td>
                        </tr>
                      );
                    })
                  : null}
              </React.Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
