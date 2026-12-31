import React, { useCallback } from 'react';
import { Button, StateView } from '../../components';
import { VirtualList } from '../../components/VirtualList';
import { handoffToFinGPT, handoffToLogicIntake } from '../intel-handoffs';
import { buildDiscoveryAssetHref, safeExternalProps } from '../intel-shared';
import {
  buildAihotFinGPTPrompt,
  cleanSourceLabel,
  deriveCompactUrlHint,
  sanitizeAihotItemDisplay,
  shortSymbolCode,
} from './aihot-helpers';
import type {
  AihotCardItem,
  AihotDigestKind,
  AihotLeadModel,
  AihotSectionGroup,
  RemoteAihotDigest,
  RemoteAihotSummary,
  RemoteAihotTopic,
} from './aihot-types';

const AIHOT_VIRTUAL_THRESHOLD = 80;

export interface AihotFeedSectionProps {
  aihotKind: AihotDigestKind;
  aihotLoading: boolean;
  activeAihotDigest: RemoteAihotDigest | null;
  aihotSummary: RemoteAihotSummary | null;
  aihotLead: AihotLeadModel | null;
  showAihotHero: boolean;
  selectedAihotSection: string;
  aihotQuery: string;
  visibleAihotSections: AihotSectionGroup[];
  aihotHotTopics: RemoteAihotTopic[];
  onResetFilters: () => void;
  onOpenStory: (storyId: string, fallback?: AihotCardItem) => void;
}

export function AihotFeedSection({
  aihotKind,
  aihotLoading,
  activeAihotDigest,
  aihotSummary,
  aihotLead,
  showAihotHero,
  selectedAihotSection,
  aihotQuery,
  visibleAihotSections,
  aihotHotTopics,
  onResetFilters,
  onOpenStory,
}: AihotFeedSectionProps) {
  const renderAihotCard = useCallback(
    (item: AihotCardItem) => {
      const hasChips =
        item.matchedHoldings.length > 0 ||
        item.matchedWatchlist.length > 0 ||
        item.matchedThemes.length > 0;
      const primarySymbol =
        item.matchedHoldings[0]?.symbol || item.matchedWatchlist[0]?.symbol || undefined;
      const primaryThemeSlug = item.matchedThemes[0]?.slug || undefined;
      const aiActionsEl = (
        <div
          className="rwb-nc-card-actions rwb-opinion-actions rwb-hover-actions"
          onClick={(e) => e.stopPropagation()}
        >
          <button
            type="button"
            className="d-text-button"
            data-nc-action="logic"
            data-logic-intake-handoff={item.key}
            aria-label="送入逻辑拆解（Logic OS）"
            data-tooltip="送入逻辑拆解（Logic OS）"
            onClick={() =>
              handoffToLogicIntake({
                title: item.title,
                text:
                  [item.summary, item.externalUrl ? `原文：${item.externalUrl}` : '']
                    .filter(Boolean)
                    .join('\n\n') || item.title,
                source_label: item.sourceName || 'AI 资讯',
                evidence_tier: 'L2',
                doc_date: item.date,
                target_symbol: primarySymbol,
                target_theme_slug: primaryThemeSlug,
              })
            }
          >
            入逻辑库
          </button>
          <button
            type="button"
            className="d-text-button is-primary-text"
            data-nc-action="fingpt"
            onClick={() =>
              handoffToFinGPT({
                prompt: buildAihotFinGPTPrompt(
                  item.title,
                  item.summary,
                  item.sourceName,
                  item.externalUrl,
                ),
                title: item.title,
                toastPrefix: '已带入 AI 资讯到 FinGPT',
              })
            }
          >
            AI 解读
          </button>
        </div>
      );

      if (item.compact) {
        const hintText = item.compactUrlHint || deriveCompactUrlHint(item.externalUrl);
        return (
          <article
            key={item.key}
            className="rwb-aihot-compact-row"
            data-aihot-card={item.key}
            data-aihot-compact="true"
            onClick={() => onOpenStory(item.storyId || '', item)}
          >
            <span className="rwb-news-source-tag" data-tooltip={item.sourceTooltip || undefined}>
              {item.sourceName}
            </span>
            {item.externalUrl ? (
              <a
                href={item.externalUrl}
                {...safeExternalProps(item.externalUrl)}
                className="rwb-aihot-compact-title rwb-aihot-ext-link"
                data-tooltip={item.externalUrl}
                onClick={(e) => e.stopPropagation()}
              >
                {hintText} ↗
              </a>
            ) : (
              <span className="rwb-aihot-compact-title" data-tooltip={hintText}>
                {hintText}
              </span>
            )}
            {aiActionsEl}
          </article>
        );
      }

      return (
        <article
          key={item.key}
          className={`rwb-news-card${item.matchedHoldings.length > 0 ? ' is-holding-hit' : ''}${hasChips ? '' : ' is-chipless'}`}
          data-aihot-card={item.key}
          onClick={() => onOpenStory(item.storyId || '', item)}
        >
          <div className="rwb-news-card-meta">
            <span className="rwb-news-source-tag" data-tooltip={item.sourceTooltip || undefined}>
              {item.sourceName}
            </span>
            <span className="rwb-aihot-meta-sep" aria-hidden="true">
              ·
            </span>
            <span className="rwb-news-sector-tag">{item.sectionLabel}</span>
            {item.sourceCount || item.signalCount ? (
              <>
                <span className="rwb-aihot-meta-sep" aria-hidden="true">
                  ·
                </span>
                <span className="rwb-aihot-signal-tag">
                  {item.sourceCount ? `${item.sourceCount} 源` : ''}
                  {item.sourceCount && item.signalCount ? ' · ' : ''}
                  {item.signalCount ? `${item.signalCount} 信号` : ''}
                </span>
              </>
            ) : null}
            {item.externalUrl ? (
              <>
                <span className="rwb-aihot-meta-sep" aria-hidden="true">
                  ·
                </span>
                <a
                  href={item.externalUrl}
                  {...safeExternalProps(item.externalUrl)}
                  className="rwb-aihot-ext-link"
                  onClick={(e) => e.stopPropagation()}
                >
                  原文 ↗
                </a>
              </>
            ) : null}
            {!hasChips ? aiActionsEl : null}
          </div>
          <h4 className="rwb-news-card-title">{item.title}</h4>
          {item.summary ? <p className="rwb-news-card-excerpt">{item.summary}</p> : null}
          {hasChips ? (
            <div className="rwb-news-card-foot">
              <div className="rwb-news-stock-row" onClick={(e) => e.stopPropagation()}>
                {item.matchedHoldings.map((h) => (
                  <a
                    key={`ai-hold-${h.symbol}`}
                    href={buildDiscoveryAssetHref(h.symbol, 'stock', 'overview')}
                    className="rwb-news-stock-chip is-holding"
                    data-nc-chip="holding"
                    data-tooltip={`当前持仓 · 点击进入 ${h.symbol} F9`}
                  >
                    <span>持仓 · {h.name}</span>
                    <span className="rwb-nc-entity-code">{shortSymbolCode(h.symbol)}</span>
                  </a>
                ))}
                {item.matchedWatchlist.map((w) => (
                  <a
                    key={`ai-wl-${w.symbol}`}
                    href={buildDiscoveryAssetHref(w.symbol, 'stock', 'overview')}
                    className="rwb-news-stock-chip is-watch"
                    data-nc-chip="watchlist"
                    data-tooltip={`自选股 · 点击进入 ${w.symbol} F9`}
                  >
                    <span>自选 · {w.name}</span>
                    <span className="rwb-nc-entity-code">{shortSymbolCode(w.symbol)}</span>
                  </a>
                ))}
                {item.matchedThemes.map((t) => (
                  <a
                    key={`ai-theme-${t.slug}`}
                    href={`#/frameworks/themes?theme=${encodeURIComponent(t.slug)}`}
                    className="rwb-news-theme-chip"
                    data-nc-chip="logic-theme"
                    data-tooltip={`Logic OS 活跃主线：${t.name}`}
                  >
                    <span>主线 · {t.name}</span>
                  </a>
                ))}
              </div>
              {aiActionsEl}
            </div>
          ) : null}
        </article>
      );
    },
    [onOpenStory],
  );

  return (
    <>
      <section className="rwb-news-main" aria-label="AI 资讯精选">
        {aihotLoading && !activeAihotDigest && !aihotSummary ? (
          <div className="rwb-news-skeleton-list" role="status" aria-label="正在加载 AI 资讯">
            {[0, 1, 2, 3].map((idx) => (
              <div key={idx} className="rwb-news-skeleton-card" aria-hidden="true">
                <div className="rwb-skel rwb-skel-title is-w2" />
                <div className="rwb-skel rwb-skel-line" />
                <div className="rwb-skel rwb-skel-line is-short" />
              </div>
            ))}
          </div>
        ) : (
          <>
            {showAihotHero && aihotLead ? (
              <section
                className="rwb-aihot-lead-card"
                data-aihot-hero="true"
                onClick={() =>
                  onOpenStory(aihotLead.storyId || '', {
                    key: 'lead',
                    title: aihotLead.title,
                    summary: aihotLead.summary,
                    sourceName: 'AI 资讯',
                    sectionLabel: '今日聚焦',
                    matchedHoldings: [],
                    matchedWatchlist: [],
                    matchedThemes: [],
                    compact: false,
                    date: activeAihotDigest?.date || aihotSummary?.daily_date || undefined,
                  })
                }
              >
                <div className="rwb-aihot-lead-head">
                  <div className="rwb-aihot-lead-meta">
                    <span className="rwb-aihot-lead-kicker">
                      {aihotKind === 'weekly'
                        ? '本周聚焦'
                        : aihotKind === 'monthly'
                          ? '本月聚焦'
                          : '今日聚焦'}
                    </span>
                    <span className="rwb-nc-section-meta">
                      {activeAihotDigest?.date || aihotSummary?.daily_date || '最新'} · aihot.news
                    </span>
                  </div>
                  <div className="rwb-nc-card-actions" onClick={(e) => e.stopPropagation()}>
                    <button
                      type="button"
                      className="d-text-button"
                      data-nc-action="logic"
                      data-logic-intake-handoff="aihot-lead"
                      aria-label="送入逻辑拆解（Logic OS）"
                      data-tooltip="送入逻辑拆解（Logic OS）"
                      onClick={() =>
                        handoffToLogicIntake({
                          title: aihotLead.title,
                          text: aihotLead.summary || aihotLead.title,
                          source_label: 'AI 资讯 · 今日聚焦',
                          evidence_tier: 'L2',
                          doc_date: activeAihotDigest?.date || aihotSummary?.daily_date || undefined,
                        })
                      }
                    >
                      入逻辑库
                    </button>
                    <button
                      type="button"
                      className="d-text-button is-primary-text"
                      data-nc-action="fingpt"
                      onClick={() =>
                        handoffToFinGPT({
                          prompt: buildAihotFinGPTPrompt(
                            aihotLead.title,
                            aihotLead.summary,
                            'AI 资讯 · 今日聚焦',
                          ),
                          title: aihotLead.title,
                          toastPrefix: '已带入 AI 资讯到 FinGPT',
                        })
                      }
                    >
                      AI 解读
                    </button>
                  </div>
                </div>
                <h2 className="rwb-aihot-lead-title">{aihotLead.title}</h2>
                {aihotLead.summary ? (
                  <p className="rwb-aihot-lead-summary">{aihotLead.summary}</p>
                ) : null}
              </section>
            ) : null}

            {visibleAihotSections.length > 0 ? (
              visibleAihotSections.map((sec) => (
                <section key={sec.label} className="rwb-aihot-section">
                  {selectedAihotSection === '全部' ? (
                    <div className="rwb-aihot-section-head">
                      <h3 className="rwb-aihot-section-title">{sec.label}</h3>
                      <span className="rwb-nc-section-meta">{sec.items.length} 条</span>
                    </div>
                  ) : null}
                  <VirtualList
                    items={sec.items}
                    getKey={(item) => item.key}
                    estimatedItemHeight={108}
                    viewportHeight={720}
                    overscan={6}
                    threshold={AIHOT_VIRTUAL_THRESHOLD}
                    className="rwb-news-feed"
                    ariaLabel={`${sec.label} AI 资讯流`}
                    renderItem={renderAihotCard}
                  />
                </section>
              ))
            ) : (
              <StateView
                variant="empty"
                title="暂无匹配的 AI 资讯"
                action={
                  aihotQuery || selectedAihotSection !== '全部' ? (
                    <Button
                      size="sm"
                      variant="secondary"
                      data-discovery-filter-reset=""
                      onClick={onResetFilters}
                    >
                      重置筛选
                    </Button>
                  ) : undefined
                }
              >
                <p>可切换栏目或清空搜索词查看完整 AI 资讯。</p>
              </StateView>
            )}
          </>
        )}
      </section>

      <aside className="rwb-news-sidebar" aria-label="AI 热点 Top 10">
        <section className="rwb-news-side-card">
          <div className="rwb-news-side-head">
            <h2 className="rwb-news-side-title">AI 热点 Top 10</h2>
            <span className="rwb-nc-section-meta">{aihotHotTopics.length} 条</span>
          </div>
          {aihotHotTopics.length > 0 ? (
            <ol className="rwb-news-rank-list">
              {aihotHotTopics.slice(0, 10).map((topic, idx) => {
                const clean = sanitizeAihotItemDisplay({
                  title: topic.title,
                  source_name: topic.source_name,
                  original_url: topic.original_url,
                  aihot_url: topic.story_url || topic.aihot_url,
                });
                return (
                  <li key={topic.id || `topic-${idx}`}>
                    <button
                      type="button"
                      className="rwb-news-rank-btn rwb-opinion-side-btn"
                      data-aihot-story-open={topic.story_id || topic.id}
                      onClick={() =>
                        onOpenStory(topic.story_id, {
                          key: topic.id || `topic-${idx}`,
                          title: clean.title,
                          summary: `${cleanSourceLabel(topic.source_name)} · ${topic.source_count} 源 · ${topic.signal_count} 信号`,
                          sourceName: cleanSourceLabel(topic.source_name),
                          sectionLabel: 'AI 热点',
                          externalUrl: clean.externalUrl,
                          storyId: topic.story_id,
                          sourceCount: topic.source_count,
                          signalCount: topic.signal_count,
                          matchedHoldings: [],
                          matchedWatchlist: [],
                          matchedThemes: [],
                          compact: false,
                        })
                      }
                    >
                      <span className={`rwb-news-rank-num${idx < 3 ? ' is-top3' : ''}`}>
                        {topic.rank || idx + 1}
                      </span>
                      <span className="rwb-opinion-side-content">
                        <span
                          className="rwb-news-rank-text rwb-nc-rank-single"
                          data-tooltip={clean.title}
                        >
                          {clean.title}
                        </span>
                        <span className="rwb-aihot-side-meta">
                          {cleanSourceLabel(topic.source_name)} · {topic.source_count} 源 ·{' '}
                          {topic.signal_count} 信号
                        </span>
                      </span>
                    </button>
                  </li>
                );
              })}
            </ol>
          ) : (
            <p className="d-inline-note">暂无匹配的 AI 热点条目。</p>
          )}
        </section>
      </aside>
    </>
  );
}
