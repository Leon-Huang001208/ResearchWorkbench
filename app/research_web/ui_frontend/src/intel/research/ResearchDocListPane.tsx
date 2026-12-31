import { Button, StateView } from '../../components';
import { ShellIcon } from '../../icons';
import { ResearchBasketBar } from './ResearchBasketBar';
import {
  formatCompactDocDate,
  formatDocDate,
  type ResearchDocItem,
  type ResearchDocsPayload,
  type ResearchRailTab,
} from './research-types';

export interface ResearchDocListPaneProps {
  activeTab: ResearchRailTab;
  activeFeedData: ResearchDocsPayload | null;
  activeFeedLoading: boolean;
  activeFeedError: string | null;
  allItemsCount: number;
  filteredDocs: ResearchDocItem[];
  selectedDocId: string | null;
  compareIds: string[];
  hasActiveFilters: boolean;
  onSelectDoc: (docId: string) => void;
  onToggleCompare: (doc: ResearchDocItem) => void;
  onBatchCompare: () => void;
  onClearBasket: () => void;
  onRetryFeed: () => void;
  onTriggerQuickAsset: (code: string, targetTab?: 'all' | 'announcement' | 'transcript') => void;
  onResetAllFilters: () => void;
}

export function ResearchDocListPane({
  activeTab,
  activeFeedData,
  activeFeedLoading,
  activeFeedError,
  allItemsCount,
  filteredDocs,
  selectedDocId,
  compareIds,
  hasActiveFilters,
  onSelectDoc,
  onToggleCompare,
  onBatchCompare,
  onClearBasket,
  onRetryFeed,
  onTriggerQuickAsset,
  onResetAllFilters,
}: ResearchDocListPaneProps) {
  return (
    <div className="rwb-res-list-pane">
      <div className={`rwb-res-list-scroll${compareIds.length > 0 ? ' has-floating-bar' : ''}`}>
        {activeFeedLoading && !activeFeedData ? (
          <div className="rwb-news-skeleton-list rwb-res-skel-pad" role="status" aria-label="正在加载研究文档">
            {[0, 1, 2, 3, 4, 5].map((idx) => (
              <div key={idx} className="rwb-news-skeleton-card" aria-hidden="true">
                <div className="rwb-news-skeleton-meta">
                  <span className="rwb-skel rwb-skel-badge is-short" />
                  <span className="rwb-skel rwb-skel-badge" />
                </div>
                <div className={`rwb-skel rwb-skel-title is-w${(idx % 3) + 1}`} />
                <div className="rwb-skel rwb-skel-line" />
                <div className="rwb-skel rwb-skel-line is-short" />
              </div>
            ))}
          </div>
        ) : activeFeedError && allItemsCount === 0 ? (
          <StateView
            variant="error"
            title="研究文档加载失败"
            action={
              <Button size="sm" variant="secondary" onClick={onRetryFeed}>
                重试
              </Button>
            }
          >
            <p>{activeFeedError}</p>
          </StateView>
        ) : filteredDocs.length === 0 ? (
          <StateView
            variant="empty"
            title={activeTab === 'transcript' ? '暂无匹配业绩纪要' : '当前条件下暂无匹配文档'}
            action={
              activeTab === 'transcript' ? (
                <div className="button-row">
                  {['NVDA.US', 'AAPL.US', 'MSFT.US'].map((sym) => (
                    <Button
                      key={sym}
                      size="sm"
                      variant="secondary"
                      onClick={() => onTriggerQuickAsset(sym, 'transcript')}
                    >
                      查 {sym}
                    </Button>
                  ))}
                </div>
              ) : hasActiveFilters ? (
                <Button size="sm" variant="secondary" onClick={onResetAllFilters}>
                  重置筛选
                </Button>
              ) : undefined
            }
          >
            <p>
              {activeTab === 'transcript'
                ? '输入美股代码（如 NVDA.US / AAPL.US）回车即可检索业绩电话会纪要。'
                : '可清空关键词、放宽时间范围或切换文档分类。'}
            </p>
          </StateView>
        ) : (
          <ul className={`rwb-res-list${compareIds.length > 0 ? ' is-comparing' : ''}`}>
            {filteredDocs.map((doc) => {
              const isSelected = selectedDocId === doc.id;
              const isChecked = compareIds.includes(doc.id);
              const fullDate = formatDocDate(doc.published_at);
              const shortDate = formatCompactDocDate(doc.published_at);
              const metaLine = [doc.doc_type, doc.source || doc.broker, doc.industry]
                .filter((part, idx, arr) => Boolean(part) && arr.indexOf(part) === idx)
                .join(' · ');
              return (
                <li
                  key={doc.id}
                  role="button"
                  tabIndex={0}
                  aria-current={isSelected ? 'true' : undefined}
                  className={`rwb-res-card rwb-res-card-compact${isSelected ? ' is-selected' : ''}${isChecked ? ' is-checked' : ''}${doc.is_holding ? ' is-holding-hit' : ''}`}
                  onClick={() => onSelectDoc(doc.id)}
                  onKeyDown={(ev) => {
                    if (ev.target !== ev.currentTarget) return;
                    if (ev.key === 'Enter' || ev.key === ' ') {
                      ev.preventDefault();
                      onSelectDoc(doc.id);
                    }
                  }}
                >
                  <div className="rwb-res-card-head-row">
                    <div className="rwb-res-card-meta-left">
                      <label
                        className={`rwb-res-check${isChecked ? ' is-checked' : ''}`}
                        onClick={(e) => e.stopPropagation()}
                        data-tooltip={
                          isChecked
                            ? '移出研报对比篮'
                            : '加入研报对比篮（最多 5 篇，支持跨分类混选）'
                        }
                      >
                        <input
                          type="checkbox"
                          aria-label={`勾选加入 FinGPT 对比篮 ${doc.title}`}
                          checked={isChecked}
                          disabled={!isChecked && compareIds.length >= 5}
                          onChange={() => onToggleCompare(doc)}
                        />
                        <span className="rwb-res-check-box" aria-hidden="true">
                          {isChecked ? <ShellIcon name="check" /> : null}
                        </span>
                      </label>
                      {doc.is_holding ? (
                        <span
                          className="rwb-res-holding-badge"
                          data-res-holding-badge="true"
                          data-tooltip="命中当前策略持仓股"
                        >
                          持仓
                        </span>
                      ) : null}
                      <span
                        className="rwb-res-card-meta-line"
                        data-tooltip={metaLine || undefined}
                      >
                        {metaLine || '—'}
                      </span>
                      {doc.is_watchlist && !doc.is_holding ? (
                        <span
                          className="rwb-res-wl-star"
                          data-tooltip="自选标的"
                          aria-label="自选标的"
                        >
                          <ShellIcon name="star" />
                        </span>
                      ) : null}
                      {doc.has_pdf ? <span className="rwb-res-inline-tag">PDF</span> : null}
                      {doc.is_deep && !doc.has_pdf ? (
                        <span className="rwb-res-inline-tag">深度</span>
                      ) : null}
                    </div>
                    <div className="rwb-res-card-meta-right">
                      {doc.stock_code ? (
                        <a
                          href={`#/assets?asset=${encodeURIComponent(doc.stock_code)}`}
                          className="rwb-res-stock-link"
                          data-tooltip={`查看 ${doc.stock_name || doc.stock_code} 行情与 F9`}
                          onClick={(e) => e.stopPropagation()}
                        >
                          {doc.stock_name ? (
                            <span className="rwb-res-stock-name">{doc.stock_name}</span>
                          ) : null}
                          <span className="rwb-res-mono rwb-res-stock-code">{doc.stock_code}</span>
                        </a>
                      ) : null}
                      <span className="rwb-res-mono rwb-res-card-time" data-tooltip={fullDate}>
                        {doc.pages ? `${doc.pages}${doc.tab_key === 'quant' ? '引' : '页'} · ` : ''}
                        {shortDate}
                      </span>
                    </div>
                  </div>
                  <h3 className="rwb-res-card-title" data-tooltip={doc.title}>
                    {doc.title}
                  </h3>
                  {doc.summary && doc.summary.trim() !== doc.title.trim() ? (
                    <p className="rwb-res-card-summary">{doc.summary}</p>
                  ) : null}
                </li>
              );
            })}
          </ul>
        )}
      </div>

      <ResearchBasketBar
        count={compareIds.length}
        onHandoff={onBatchCompare}
        onClear={onClearBasket}
      />
    </div>
  );
}
