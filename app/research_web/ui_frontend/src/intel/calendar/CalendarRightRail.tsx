import { Button, StateView } from '../../components';
import { ShellIcon } from '../../icons';
import { sanitizeHref } from '../../workspace-utils';
import { buildCalendarResearchHref, formatFlashTimestamp } from './helpers';
import { MacroTrendMiniChart } from './MacroTrendMiniChart';
import type {
  CalendarFeedItem,
  CalendarMacroTrendPayload,
  CalendarRelatedNewsItem,
} from './types';

export interface CalendarRightRailProps {
  loading: boolean;
  hasFeed: boolean;
  sortedCountdownItems: CalendarFeedItem[];
  selectedItem: CalendarFeedItem | null;
  macroTrend: CalendarMacroTrendPayload | null;
  relatedNews: CalendarRelatedNewsItem[];
  relatedLoading: boolean;
  expandedNewsId: string | null;
  confirmDeleteId: string | null;
  logicEntitiesHref?: string;
  onJumpToCountdown: (item: CalendarFeedItem) => void;
  onCloseDetail: () => void;
  onTriggerFinGPT: (item: CalendarFeedItem) => void;
  onTriggerLogicIntake: (item: CalendarFeedItem) => void;
  onToggleNewsItem: (newsId: string | null) => void;
  onRequestDeleteConfirm: (itemId: string | null) => void;
  onDeleteCustomEvent: (item: CalendarFeedItem) => void;
}

export function CalendarRightRail({
  loading,
  hasFeed,
  sortedCountdownItems,
  selectedItem,
  macroTrend,
  relatedNews,
  relatedLoading,
  expandedNewsId,
  confirmDeleteId,
  onJumpToCountdown,
  onCloseDetail,
  onTriggerFinGPT,
  onTriggerLogicIntake,
  onToggleNewsItem,
  onRequestDeleteConfirm,
  onDeleteCustomEvent,
}: CalendarRightRailProps) {
  const selectedSymbol = selectedItem ? selectedItem.stock_code || selectedItem.logic_entity_symbol || '' : '';

  return (
    <aside className="rwb-cal2-rail" aria-label="重磅倒计时与事件详情">
      {!selectedItem ? (
        <div className="rwb-cal2-upcoming">
          <div className="rwb-cal2-rail-head">
            <h2>重磅倒计时</h2>
            <span>未来 60 天</span>
          </div>
          {loading && !hasFeed ? (
            <div className="rwb-inline-skel-rows" aria-hidden="true">
              <span className="rwb-skel-bar is-col-lg is-w1" />
              <span className="rwb-skel-bar is-col-lg is-w2" />
              <span className="rwb-skel-bar is-col-lg is-w3" />
            </div>
          ) : sortedCountdownItems.length ? (
            <div className="rwb-cal2-cd-list">
              {sortedCountdownItems.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className={`rwb-cal2-cd-item${item.is_holding ? ' is-holding' : ''}`}
                  onClick={() => onJumpToCountdown(item)}
                >
                  <div className="rwb-cal2-cd-info">
                    <div className="rwb-cal2-cd-name" data-tooltip={item.title}>
                      {item.title}
                    </div>
                    <div className="rwb-cal2-cd-meta">
                      {item.is_holding ? (
                        <span className="rwb-cal2-cd-badge is-hold" data-cal-countdown-badge="holding">
                          持仓
                        </span>
                      ) : null}
                      {item.is_logic_node ? (
                        <span className="rwb-cal2-cd-badge is-logic" data-cal-countdown-badge="logic-node">
                          逻辑节点
                        </span>
                      ) : null}
                      {!item.is_holding && item.is_watchlist ? (
                        <span className="rwb-cal2-cd-badge is-wl">自选</span>
                      ) : null}
                      <span>
                        {item.date.slice(5)} · {item.region_label}
                      </span>
                    </div>
                  </div>
                  <span className="rwb-cal2-cd-days">
                    {item.days_until === 0 ? '今日' : `${item.days_until}天后`}
                  </span>
                </button>
              ))}
            </div>
          ) : (
            <StateView variant="empty" title="暂无未来 60 天重磅日程" />
          )}
        </div>
      ) : (
        <article className="rwb-cal2-detail" key={selectedItem.id}>
          <button type="button" className="rwb-cal2-back-btn" onClick={onCloseDetail}>
            <ShellIcon name="chevronLeft" />
            <span>返回倒计时</span>
          </button>

          {selectedItem.is_holding || selectedItem.is_logic_node || selectedItem.is_watchlist ? (
            <div className="rwb-cal2-detail-badges">
              {selectedItem.is_holding ? (
                <span className="rwb-cal2-tag is-hold" data-cal-detail-badge="holding">
                  持仓防踩雷
                </span>
              ) : null}
              {selectedItem.is_logic_node ? (
                <span className="rwb-cal2-tag is-logic" data-cal-detail-badge="logic-node">
                  逻辑节点
                </span>
              ) : null}
              {selectedItem.is_watchlist ? (
                <span className="rwb-cal2-tag is-wl">自选</span>
              ) : null}
            </div>
          ) : null}

          <h2 className="rwb-cal2-detail-title">{selectedItem.title}</h2>
          {selectedItem.original_title ? (
            <p className="rwb-cal2-detail-orig">{selectedItem.original_title}</p>
          ) : null}
          <div className="rwb-cal2-detail-meta">
            <span>
              {selectedItem.date}
              {selectedItem.end_date ? ` 至 ${selectedItem.end_date}` : ''} {selectedItem.time_label}
            </span>
            <span>· {selectedItem.region_label}</span>
            <span>· {selectedItem.sub_category || selectedItem.category_label}</span>
          </div>

          {/* Logic OS Verification Node Direct Jump */}
          {selectedItem.is_logic_node ? (
            <div className="rwb-cal2-logic-jump" data-cal-logic-jump="true">
              <div className="rwb-cal2-logic-jump-meta">
                <ShellIcon name="layers" />
                <span
                  className="rwb-cal2-logic-jump-name"
                  data-tooltip={selectedItem.logic_theme_name || 'Logic OS 验证节点'}
                >
                  {selectedItem.logic_theme_name || 'Logic OS 验证节点'}
                </span>
              </div>
              <div className="rwb-cal2-logic-jump-links">
                {selectedItem.logic_theme_slug ? (
                  <a
                    className="rwb-cal2-detail-link"
                    href={`#/frameworks/themes?theme=${encodeURIComponent(selectedItem.logic_theme_slug)}`}
                    data-cal-logic-link="theme"
                  >
                    核验主线 ↗
                  </a>
                ) : (
                  <a
                    className="rwb-cal2-detail-link"
                    href="#/frameworks/entities"
                    data-cal-logic-link="entities"
                  >
                    标的档案 ↗
                  </a>
                )}
                {selectedItem.logic_theme_slug && selectedItem.logic_entity_symbol ? (
                  <a
                    className="rwb-cal2-detail-link"
                    href="#/frameworks/entities"
                    data-cal-logic-link="entities"
                  >
                    标的档案 ↗
                  </a>
                ) : null}
              </div>
            </div>
          ) : null}

          {selectedItem.previous || selectedItem.forecast || selectedItem.actual ? (
            <dl className="rwb-cal2-detail-kv">
              <div>
                <dt>前值</dt>
                <dd className="is-muted">{selectedItem.previous || '—'}</dd>
              </div>
              <div>
                <dt>预期</dt>
                <dd className="is-muted">{selectedItem.forecast || '—'}</dd>
              </div>
              <div>
                <dt>公布</dt>
                <dd
                  className={
                    selectedItem.surprise_direction === 'up'
                      ? 'is-up'
                      : selectedItem.surprise_direction === 'down'
                        ? 'is-down'
                        : ''
                  }
                >
                  {selectedItem.actual || selectedItem.imminent_label || '待公布'}
                </dd>
              </div>
            </dl>
          ) : null}

          {/* Macro Event 6-Period Historical Trend Mini-Chart (pure SVG, hidden cleanly if unavailable) */}
          {selectedItem.category === 'macro' && macroTrend?.available ? (
            <MacroTrendMiniChart trend={macroTrend} />
          ) : null}

          {selectedItem.summary ? <p className="rwb-cal2-detail-note">{selectedItem.summary}</p> : null}
          <div className="rwb-cal2-detail-source">来源：{selectedItem.source}</div>

          <div className="rwb-cal2-detail-actions">
            <Button
              variant="primary"
              size="sm"
              data-cal-action="fingpt"
              onClick={() => onTriggerFinGPT(selectedItem)}
            >
              FinGPT 预演
            </Button>
            <Button
              variant="secondary"
              size="sm"
              data-cal-action="logic-intake"
              onClick={() => onTriggerLogicIntake(selectedItem)}
            >
              入逻辑库
            </Button>
            {selectedSymbol ? (
              <a
                className="rwb-cal2-detail-link"
                href={`#/assets?asset=${encodeURIComponent(selectedSymbol)}`}
              >
                {selectedSymbol} F9 ↗
              </a>
            ) : null}
            {(() => {
              const href = sanitizeHref(selectedItem.source_url || undefined);
              return href ? (
                <a href={href} target="_blank" rel="noopener noreferrer" className="rwb-cal2-detail-link">
                  原站 ↗
                </a>
              ) : null;
            })()}
          </div>

          {/* Related Last-48h News & Direct Jump to Research Insights */}
          <section className="rwb-cal2-related" data-cal-related-news="true" aria-label="相关 48 小时快讯与研报">
            <div className="rwb-cal2-related-head">
              <h3 className="rwb-cal2-related-title">相关 48h 快讯</h3>
              <a
                className="rwb-cal2-detail-link"
                href={buildCalendarResearchHref(selectedItem)}
                data-cal-research-link="true"
              >
                查相关研报/纪要 ↗
              </a>
            </div>
            {relatedLoading ? (
              <div className="rwb-inline-skel-rows" aria-hidden="true">
                <span className="rwb-skel-bar is-col-lg is-w1" />
                <span className="rwb-skel-bar is-col-md is-w2" />
              </div>
            ) : relatedNews.length > 0 ? (
              <div className="rwb-cal2-related-list">
                {relatedNews.map((flash) => {
                  const isOpen = expandedNewsId === flash.id;
                  const safeFlashUrl = sanitizeHref(flash.url || undefined);
                  return (
                    <div
                      key={flash.id}
                      className={`rwb-cal2-related-item${isOpen ? ' is-open' : ''}`}
                    >
                      <button
                        type="button"
                        className="rwb-cal2-related-btn"
                        aria-expanded={isOpen}
                        onClick={() => onToggleNewsItem(isOpen ? null : flash.id)}
                      >
                        <span className="rwb-cal2-related-meta">
                          <span className="rwb-cal2-related-time">{formatFlashTimestamp(flash.ts)}</span>
                          {flash.src ? <span>· {flash.src}</span> : null}
                        </span>
                        <span className="rwb-cal2-related-headline" data-tooltip={flash.title}>
                          {flash.title}
                        </span>
                      </button>
                      {isOpen ? (
                        <div className="rwb-cal2-related-body">
                          {flash.text ? <p className="rwb-cal2-related-text">{flash.text}</p> : null}
                          {safeFlashUrl ? (
                            <a
                              href={safeFlashUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="rwb-cal2-detail-link"
                            >
                              原文 ↗
                            </a>
                          ) : null}
                        </div>
                      ) : null}
                    </div>
                  );
                })}
              </div>
            ) : (
              <p className="rwb-cal2-related-empty">近 48 小时暂无直接关联快讯</p>
            )}
          </section>

          {selectedItem.is_custom ? (
            <div className="rwb-cal2-custom-delete">
              {confirmDeleteId === selectedItem.id ? (
                <>
                  <Button
                    variant="danger"
                    size="sm"
                    onClick={() => onDeleteCustomEvent(selectedItem)}
                  >
                    删除
                  </Button>
                  <Button variant="ghost" size="sm" onClick={() => onRequestDeleteConfirm(null)}>
                    取消
                  </Button>
                </>
              ) : (
                <Button
                  variant="ghost"
                  size="sm"
                  className="rwb-cal2-del-trigger"
                  onClick={() => onRequestDeleteConfirm(selectedItem.id)}
                >
                  <ShellIcon name="trash" />
                  <span>删除此自建日程</span>
                </Button>
              )}
            </div>
          ) : null}
        </article>
      )}
    </aside>
  );
}
