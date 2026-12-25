import React, { useEffect, useId, useMemo, useRef, useState } from 'react';
import {
  Badge,
  Button,
  Field,
  GlassCard,
  GlassModal,
  GlassSurface,
  RefreshButton,
  SegmentedControl,
  Select,
  StateView,
  StatusBanner,
  ToggleSwitch,
  notifyToast,
} from './components';
import { ShellIcon } from './icons';
import { DataTable, SafeMarkdown, sanitizeHref, type DataTableColumn, type DataTableRow } from './workspace-utils';
import type {
  DossierDetailModel,
  HotEventCardModel,
  HotEventDetailModel,
  HotInsightBriefing,
  HotInsightCluster,
  IntelDetailDrawerModel,
  IntelEventItem,
  IntelWorkspaceProps,
} from './workspace-types';
import { IntelSearchBox } from './intel/IntelSearchBox';
import { handoffToLogicIntake } from './intel/intel-handoffs';
import {
  IntelNavStrip,
  NEWS_INDUSTRY_SECTORS,
  NEWS_MACRO_SECTORS,
  buildDiscoveryAssetHref,
  formatPctChip,
  mapDiscoveryCategoryToInstituteGroup,
  safeExternalProps,
  shortSectorLabel,
} from './intel/intel-shared';

type ExtendedAihotHotEntry = NonNullable<
  NonNullable<IntelWorkspaceProps['aihot']>['hotEntries']
>[number] & {
  participants?: Array<{ name: string; kind?: string }>;
  participantCount?: number;
  sourceCount?: number;
  trend?: string;
  trendPct?: number | null;
  latest?: string;
  spark?: number[];
};

const DOSSIER_KIND_LABELS: Record<string, string> = {
  opinion: '观点',
  catalyst: '催化剂',
  risk: '风险',
  note: '研究笔记',
  signal: '信号',
};

const DOSSIER_STATE_LABELS: Record<string, string> = {
  open: '待验证',
  supported: '已获支持',
  refuted: '已被反证',
  resolved: '已解除',
  dismissed: '已排除',
};

const DOSSIER_METHOD_OPTIONS = [
  { value: 'company', label: '公司研究' },
  { value: 'industry', label: '行业研究' },
  { value: 'research_prep', label: '调研准备' },
  { value: 'update_view', label: '研报增量与观点修订' },
  { value: 'check_risk', label: '风险检查' },
  { value: 'earnings_gap', label: '预期差观察' },
];


const HOT_TABS: Array<{ id: NonNullable<IntelWorkspaceProps['hot']>['view']; label: string }> = [
  { id: 'events', label: '事件' },
  { id: 'sources', label: '来源覆盖' },
  { id: 'channels', label: '频道配置' },
  { id: 'briefs', label: '简报' },
  { id: 'research', label: '研究与报告' },
  { id: 'follows', label: '我的关注' },
  { id: 'plans', label: '周期简报' },
];

const AI_NEWS_SECTIONS: Array<{ id: string; label: string }> = [
  { id: 'sources', label: '信源' },
  { id: 'content', label: '采编内容' },
  { id: 'runs', label: '阶段与出刊' },
  { id: 'settings', label: '标准与预算' },
  { id: 'models', label: '模型配置' },
  { id: 'audit', label: '审计' },
  { id: 'evaluation', label: '模型评测' },
];

function IntelDetailDrawer({
  detail,
  onClose,
  onRetry,
  onHandoff,
}: {
  detail: IntelDetailDrawerModel;
  onClose: () => void;
  onRetry: () => void;
  onHandoff?: (id: string) => void;
}) {
  const safeSourceUrl = sanitizeHref(detail.sourceUrl);
  return (
    <aside
      className="intel-detail"
      aria-label={detail.kind === 'report' ? '研报详情' : '事件详情'}
    >
      <header className="intel-detail-header">
        <strong id="intel-detail-title" tabIndex={-1}>
          {detail.kind === 'report' ? '研报阅读' : '事件与证据'}
        </strong>
        <div className="button-row">
          <Button
            variant="ghost"
            size="sm"
            data-logic-intake-handoff={detail.id}
            onClick={() => {
              const bodyParts = [
                detail.summary,
                detail.explanation,
                detail.fullContentMarkdown,
                ...(detail.articles || []).slice(0, 3).map((a) => a.content || a.originalContent || ''),
              ]
                .map((p) => String(p || '').trim())
                .filter(Boolean);
              handoffToLogicIntake({
                title: detail.title,
                text: bodyParts.join('\n\n') || detail.title,
                source_label:
                  detail.sourceLabel ||
                  detail.metaTags?.[0] ||
                  (detail.kind === 'report' ? '研报详情' : '事件情报'),
                evidence_tier: 'L2',
                doc_date: detail.timeLabel,
              });
            }}
          >
            <ShellIcon name="layers" />
            <span>送入逻辑拆解</span>
          </Button>
          <Button
            variant="ghost"
            size="sm"
            data-intel-handoff={detail.id}
            onClick={() => onHandoff?.(detail.id)}
          >
            深入研究
          </Button>
          <Button
            variant="ghost"
            size="sm"
            data-intel-action="close"
            aria-label="关闭详情"
            onClick={onClose}
          >
            关闭 <ShellIcon name="close" />
          </Button>
        </div>
      </header>
      <div className="intel-detail-body">
        {detail.loading ? (
          <div className="rwb-inline-skel-rows" role="status" aria-label="正在读取详情与原文依据">
            <div className="rwb-skel-bar is-hero-title" />
            <div className="rwb-skel-bar is-line" />
            <div className="rwb-skel-bar is-line" />
            <div className="rwb-skel-bar is-line is-short" />
          </div>
        ) : null}
        {detail.error ? (
          <StatusBanner
            tone="danger"
            actions={
              <Button size="sm" variant="secondary" data-intel-action="detail-retry" onClick={onRetry}>
                重试详情
              </Button>
            }
          >
            {detail.error}
          </StatusBanner>
        ) : null}
        <div className="intel-item-meta">
          {(detail.metaTags || []).map((tagText, idx) => (
            <span key={`${tagText}-${idx}`} className="intel-tag">
              {tagText}
            </span>
          ))}
          {detail.timeLabel ? <time>{detail.timeLabel}</time> : null}
        </div>
        <h2>{detail.title}</h2>
        {detail.summary ? <p>{detail.summary}</p> : null}
        {safeSourceUrl ? (
          <a
            className="intel-source-link"
            href={safeSourceUrl}
            {...safeExternalProps(safeSourceUrl)}
          >
            {detail.sourceLabel || '查看原文'} ↗
          </a>
        ) : null}
        {detail.explanation ? (
          <section className="intel-detail-section">
            <h3>已有解读</h3>
            <p>{detail.explanation}</p>
          </section>
        ) : null}
        {(detail.extractions || []).map((ext, idx) => (
          <section key={`${ext.label}-${idx}`} className="intel-detail-section">
            <h3>{ext.label}</h3>
            {ext.items.map((item, i) => (
              <div key={i} className="intel-evidence">
                <p>{item.text}</p>
                {item.quote ? <blockquote>{item.quote}</blockquote> : null}
              </div>
            ))}
          </section>
        ))}
        {(detail.sections || []).map((sec, idx) => (
          <details key={`${sec.title}-${idx}`} className="intel-detail-section">
            <summary>
              <strong>{sec.title}</strong>{' '}
              {sec.statusLabel ? <span className="intel-tag">{sec.statusLabel}</span> : null}
            </summary>
            <div className="intel-document">
              {sec.summary ? <p>{sec.summary}</p> : null}
              {sec.topics?.length ? (
                <div className="intel-item-meta">
                  {sec.topics.map((topic, tIdx) => (
                    <span key={`${topic}-${tIdx}`} className="intel-tag">
                      {topic}
                    </span>
                  ))}
                </div>
              ) : null}
              {(sec.points || []).map((pt, pIdx) => (
                <div key={pIdx} className="intel-evidence">
                  <p>{pt.text}</p>
                  {pt.quote ? <blockquote>{pt.quote}</blockquote> : null}
                </div>
              ))}
              {sec.risks?.length ? (
                <div>
                  <h4>风险与不确定性</h4>
                  {sec.risks.map((risk, rIdx) => (
                    <p key={rIdx}>{risk}</p>
                  ))}
                </div>
              ) : null}
              {sec.markdown ? <SafeMarkdown content={sec.markdown} /> : null}
              {!sec.summary && !sec.points?.length && !sec.markdown ? (
                <p className="muted">本章节尚无分析结果。</p>
              ) : null}
            </div>
            {sec.original ? (
              <details>
                <summary>本章节原文</summary>
                <p>{sec.original}</p>
              </details>
            ) : null}
          </details>
        ))}
        {detail.kind === 'event' ? (
          <section className="intel-detail-section">
            <h3>原始报道 · {(detail.articles || []).length} 篇</h3>
            {detail.articles?.length ? (
              detail.articles.map((art, idx) => {
                const artHref = sanitizeHref(art.url);
                return (
                  <article key={idx} className="intel-evidence">
                    <div className="intel-item-meta">
                      <span>{art.source || '原始来源'}</span>
                      {art.receivedAt ? <time>{art.receivedAt}</time> : null}
                    </div>
                    {artHref ? (
                      <a className="intel-source-link" href={artHref} {...safeExternalProps(artHref)}>
                        查看原文 ↗
                      </a>
                    ) : null}
                    {art.content ? <p>{art.content}</p> : null}
                    {art.originalContent && art.originalContent !== art.content ? (
                      <details>
                        <summary>展开完整原文</summary>
                        <p>{art.originalContent}</p>
                      </details>
                    ) : null}
                  </article>
                );
              })
            ) : (
              <p className="muted">暂无原始报道。</p>
            )}
          </section>
        ) : null}
        {detail.revisions?.length ? (
          <details className="intel-detail-section">
            <summary>版本记录 · {detail.revisions.length}</summary>
            {detail.revisions.map((rev, idx) => (
              <div key={idx} className="intel-evidence">
                <span className="intel-tag">版本 {String(rev.revision ?? '待核实')}</span>
                {rev.reason ? <p>{rev.reason}</p> : null}
                {rev.updatedAt ? <span className="muted small">{rev.updatedAt}</span> : null}
              </div>
            ))}
          </details>
        ) : null}
        {detail.fullContentMarkdown ? (
          <details className="intel-detail-section" open={!detail.sections?.length}>
            <summary>完整报告原文</summary>
            <div className="intel-document">
              <SafeMarkdown content={detail.fullContentMarkdown} />
            </div>
          </details>
        ) : null}
      </div>
    </aside>
  );
}

function IntelFeedView({
  props,
}: {
  props: IntelWorkspaceProps;
}) {
  const intel = props.intel;
  const openerRef = useRef<HTMLElement | null>(null);
  const wasDetailOpenRef = useRef(false);
  const onIntelActionRef = useRef(props.onIntelAction);
  onIntelActionRef.current = props.onIntelAction;
  const [stockCodeDraft, setStockCodeDraft] = useState(intel?.code || '');

  useEffect(() => {
    setStockCodeDraft(intel?.code || '');
  }, [intel?.code]);

  const isDetailOpen = Boolean(intel?.detail);

  useEffect(() => {
    if (isDetailOpen && !wasDetailOpenRef.current) {
      if (document.activeElement instanceof HTMLElement) {
        openerRef.current = document.activeElement;
      }
      const titleEl = document.getElementById('intel-detail-title');
      titleEl?.focus({ preventScroll: true });
    } else if (!isDetailOpen && wasDetailOpenRef.current) {
      const prior = openerRef.current;
      openerRef.current = null;
      if (prior && prior.isConnected) {
        prior.focus({ preventScroll: true });
      }
    }
    wasDetailOpenRef.current = isDetailOpen;
  }, [isDetailOpen]);

  useEffect(() => {
    if (!isDetailOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        onIntelActionRef.current?.('close');
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [isDetailOpen]);

  if (!intel) return null;

  const renderEventRow = (item: IntelEventItem) => (
    <button
      key={item.id}
      type="button"
      className="intel-event-row"
      data-intel-action="event"
      data-id={item.id}
      onClick={(e) => {
        openerRef.current = e.currentTarget;
        props.onIntelAction?.('event', item.id);
      }}
    >
      <span className="intel-item-meta">
        {item.impact ? <span className="intel-tag">影响力：{item.impact}</span> : null}
        {item.credibility ? <span className="intel-tag">可信度：{item.credibility}</span> : null}
        {item.updatedAt ? <time>{item.updatedAt}</time> : null}
      </span>
      <strong>{item.title}</strong>
      {item.priorityReason || item.lastChange ? (
        <p>{item.priorityReason || item.lastChange}</p>
      ) : null}
      <span className="intel-item-meta">
        {(item.groups || []).join(' · ')}
        {item.reportCount ? ` · ${item.reportCount} 篇报道` : ''}
      </span>
    </button>
  );

  const visibleEvents = (intel.events || []).slice(0, intel.limit || 20);
  const visibleArticles = (intel.articles || []).slice(0, intel.limit || 20);

  return (
    <div className="intel-page hot-reader">
      <header className="intel-page-header rwb-sticky-page-head">
        <div>
          <span className="eyebrow">RESEARCH INTELLIGENCE</span>
          <h1>{props.title || '研究情报'}</h1>
          <p className="muted">{props.subtitle || '跨来源阅读资讯，追踪事件变化与原文证据。'}</p>
        </div>
        {intel.tab !== 'events' ? (
          <div className="button-row">
            <RefreshButton
              size="sm"
              label="刷新资讯"
              loadingLabel="读取中…"
              loading={Boolean(props.loading)}
              data-intel-refresh=""
              data-intel-action="refresh"
              onClick={() => (props.onIntelAction ? props.onIntelAction('refresh') : props.onRefresh?.())}
            />
            <Button
              variant="ghost"
              data-intel-handoff="overview"
              onClick={() => props.onIntelAction?.('handoff', intel.tab)}
            >
              带入研究会话
            </Button>
          </div>
        ) : null}
      </header>

      <IntelNavStrip tabs={props.navTabs} dataTabAttr />

      <div className={`intel-reading-layout ${intel.detail ? 'has-detail' : ''}`}>
        <div className="intel-main" aria-label={intel.tab}>
          {props.error ? (
            <StatusBanner
              tone="danger"
              actions={
                <Button size="sm" variant="ghost" onClick={() => props.onIntelAction?.('refresh')}>
                  重试
                </Button>
              }
            >
              {props.error}
            </StatusBanner>
          ) : null}
          {props.loading ? (
            <div className="rwb-news-skeleton-list" role="status" aria-label="正在读取资讯">
              {[0, 1, 2, 3].map((idx) => (
                <div key={idx} className="rwb-news-skeleton-card" aria-hidden="true">
                  <div className="rwb-news-skeleton-meta">
                    <span className="rwb-skel rwb-skel-clock" />
                    <span className="rwb-skel rwb-skel-badge" />
                  </div>
                  <div className={`rwb-skel rwb-skel-title is-w${(idx % 3) + 1}`} />
                  <div className="rwb-skel rwb-skel-line is-short" />
                </div>
              ))}
            </div>
          ) : null}

          {intel.tab === 'overview' ? (
            <>
              <div className="intel-overview-meta">
                <span className="intel-live-dot" aria-hidden="true" />
                <span>判断时点 {intel.asOf || '待核实'}</span>
                <span>{Number(intel.totalCount ?? visibleEvents.length).toLocaleString()} 条事件</span>
                {intel.cacheStale ? <span className="intel-tag">上次结果 · 等待上游更新</span> : null}
              </div>
              {intel.panelError ? <StatusBanner tone="warning">{intel.panelError}</StatusBanner> : null}

              <section className="intel-section">
                <div className="section-heading">
                  <h2>持续演进的事件焦点</h2>
                </div>
                {intel.stories?.length ? (
                  <div className="intel-story-grid">
                    {intel.stories.map((story, idx) => (
                      <article key={story.id || `story-${idx}`} className="intel-story">
                        <div className="intel-item-meta">
                          <span className="intel-tag">{story.focusLevel || '持续线索'}</span>
                          {story.currentStage ? <span className="intel-tag">{story.currentStage}</span> : null}
                        </div>
                        <h3>{story.title}</h3>
                        {story.whyNow ? <p>{story.whyNow}</p> : null}
                        {story.marketChain ? <p className="muted small">传导：{story.marketChain}</p> : null}
                        {story.nextWatch ? <p className="intel-next">下一观察：{story.nextWatch}</p> : null}
                        <details>
                          <summary>查看事件演变</summary>
                          {story.timeline?.length ? (
                            story.timeline.map((step, sIdx) => (
                              <div key={sIdx} className="intel-timeline-step">
                                <time>{step.at || '时间待核实'}</time>
                                {step.eventId ? (
                                  <button
                                    type="button"
                                    className="text-button"
                                    data-intel-action="event"
                                    data-id={step.eventId}
                                    onClick={() => props.onIntelAction?.('event', step.eventId)}
                                  >
                                    {step.title || '事件详情'}
                                  </button>
                                ) : step.title ? (
                                  <p>{step.title}</p>
                                ) : null}
                                {step.newInformation ? <p>{step.newInformation}</p> : null}
                              </div>
                            ))
                          ) : (
                            <p className="muted">暂无时间线。</p>
                          )}
                        </details>
                      </article>
                    ))}
                  </div>
                ) : (
                  <StateView variant="empty" title="暂无持续演进的事件焦点" />
                )}
              </section>

              <section className="intel-section">
                <div className="section-heading">
                  <h2>最近交易日行情焦点</h2>
                  <span className="muted small">已有行情与资讯判断，不代表实时行情</span>
                </div>
                {intel.tradingFocus?.length ? (
                  <div className="intel-market-grid">
                    {intel.tradingFocus.map((mk, idx) => (
                      <article key={`${mk.name}-${idx}`} className="intel-market">
                        <div className="intel-item-meta">
                          <span className="intel-tag">
                            {mk.confidenceScore == null
                              ? '置信分数：暂无分数'
                              : `置信分数：${mk.confidenceScore}/100`}
                          </span>
                          {mk.asOf ? <span>{mk.asOf}</span> : null}
                        </div>
                        <h3>{mk.name}</h3>
                        {mk.summary ? <p>{mk.summary}</p> : null}
                        <details>
                          <summary>查看观察依据</summary>
                          <p className="muted small">
                            置信分数由证据支持等级换算：低 25、中 50、高 75；不代表统计概率。
                          </p>
                          {mk.nextCheck || mk.marketAssessment ? (
                            <p>{mk.nextCheck || mk.marketAssessment}</p>
                          ) : null}
                          {(mk.counterIds || []).map((cid) => (
                            <button
                              key={cid}
                              type="button"
                              className="text-button"
                              data-intel-action="event"
                              data-id={cid}
                              onClick={() => props.onIntelAction?.('event', cid)}
                            >
                              查看反证事件
                            </button>
                          ))}
                        </details>
                      </article>
                    ))}
                  </div>
                ) : (
                  <StateView variant="empty" title="暂无行情焦点" />
                )}
              </section>

              <div className="intel-two-zones">
                <section className="intel-section">
                  <div className="section-heading">
                    <h2>潜在变化</h2>
                  </div>
                  <div className="intel-event-list">
                    {intel.potentialEvents?.length ? (
                      intel.potentialEvents.map(renderEventRow)
                    ) : (
                      <div className="intel-empty">
                        <p>暂无已识别的潜在变化。</p>
                      </div>
                    )}
                  </div>
                </section>
                <section className="intel-section">
                  <div className="section-heading">
                    <h2>反证与风险</h2>
                  </div>
                  <div className="intel-event-list">
                    {intel.challengeEvents?.length ? (
                      intel.challengeEvents.map(renderEventRow)
                    ) : (
                      <div className="intel-empty">
                        <p>暂无已识别反证，仍需持续核实。</p>
                      </div>
                    )}
                  </div>
                </section>
              </div>

              <section className="intel-section">
                <div className="section-heading">
                  <h2>哪些资讯值得看</h2>
                </div>
                <div className="intel-filters" role="search">
                  <label className="intel-search">
                    关键词
                    <input
                      id="intel-query"
                      data-intel-query=""
                      type="search"
                      value={intel.query}
                      placeholder="搜索标题、来源或内容"
                      onChange={(e) => props.onIntelFilterChange?.({ query: e.currentTarget.value })}
                    />
                  </label>
                  <label>
                    影响力
                    <Select
                      id="intel-impact"
                      data-intel-filter="impact"
                      value={intel.impact}
                      onChange={(e) => props.onIntelFilterChange?.({ impact: e.currentTarget.value })}
                    >
                      <option value="medium_high">中高影响</option>
                      <option value="high">高影响</option>
                      <option value="all">全部影响</option>
                    </Select>
                  </label>
                  <label>
                    行业
                    <Select
                      id="intel-group"
                      data-intel-filter="group"
                      value={intel.group}
                      onChange={(e) => props.onIntelFilterChange?.({ group: e.currentTarget.value })}
                    >
                      <option value="all">全部行业</option>
                      {(intel.logics || []).map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </Select>
                  </label>
                  <label>
                    线索
                    <Select
                      id="intel-category"
                      data-intel-filter="category"
                      value={intel.category}
                      onChange={(e) =>
                        props.onIntelFilterChange?.({ category: e.currentTarget.value })
                      }
                    >
                      <option value="all">全部线索</option>
                      <option value="counter">反证</option>
                      <option value="unnoticed">新焦点</option>
                      <option value="changed">新增进展</option>
                    </Select>
                  </label>
                </div>
                <div className="intel-result-meta">
                  {(intel.events || []).length.toLocaleString()} 条匹配事件
                </div>
                <div className="intel-event-list">
                  {visibleEvents.length ? (
                    visibleEvents.map(renderEventRow)
                  ) : (
                    <div className="intel-empty">
                      <ShellIcon name="search" />
                      <p>当前条件下暂无资讯。</p>
                    </div>
                  )}
                </div>
                {(intel.events || []).length > (intel.limit || 20) ? (
                  <Button
                    variant="secondary"
                    className="intel-more"
                    data-intel-action="more"
                    onClick={() => props.onIntelAction?.('more')}
                  >
                    加载更多 · 还有 {(intel.events || []).length - (intel.limit || 20)} 条
                  </Button>
                ) : null}
              </section>

              {intel.breakfastStories?.length ? (
                <section className="intel-section">
                  <div className="section-heading">
                    <h2>近七天早餐 · 持续要闻</h2>
                  </div>
                  <div className="intel-story-grid">
                    {intel.breakfastStories.map((st, idx) => (
                      <article key={st.id || `bf-${idx}`} className="intel-story">
                        <h3>{st.title}</h3>
                        {st.whyNow ? <p>{st.whyNow}</p> : null}
                        {st.marketChain ? <p>{st.marketChain}</p> : null}
                      </article>
                    ))}
                  </div>
                </section>
              ) : null}
            </>
          ) : null}

          {intel.tab === 'research-reports' ? (
            <>
              <div className="intel-result-meta">
                共 {Number(intel.totalCount || 0).toLocaleString()} 篇研报 · 第{' '}
                {Math.floor((intel.offset || 0) / 20) + 1} 页
              </div>
              <div className="intel-event-list">
                {intel.reports?.length ? (
                  intel.reports.map((rep) => (
                    <button
                      key={rep.id}
                      type="button"
                      className="intel-event-row"
                      data-intel-action="report"
                      data-id={rep.id}
                      onClick={(e) => {
                        openerRef.current = e.currentTarget;
                        props.onIntelAction?.('report', rep.id);
                      }}
                    >
                      <span className="intel-item-meta">
                        <span>{rep.source || '研究报告'}</span>
                        {rep.publishedAt ? <time>{rep.publishedAt}</time> : null}
                        {rep.statusLabel ? <span className="intel-tag">{rep.statusLabel}</span> : null}
                      </span>
                      <strong>{rep.title}</strong>
                      {rep.summary ? <p>{rep.summary}</p> : null}
                    </button>
                  ))
                ) : (
                  <div className="intel-empty">
                    <p>暂无研究报告。</p>
                  </div>
                )}
              </div>
              <div className="intel-pagination">
                <Button
                  variant="secondary"
                  data-intel-action="report-prev"
                  disabled={!intel.offset || Boolean(props.loading)}
                  onClick={() => props.onIntelAction?.('report-prev')}
                >
                  上一页
                </Button>
                <Button
                  variant="secondary"
                  data-intel-action="report-next"
                  disabled={
                    (intel.offset || 0) + (intel.reports?.length || 0) >=
                      Number(intel.totalCount || 0) || Boolean(props.loading)
                  }
                  onClick={() => props.onIntelAction?.('report-next')}
                >
                  下一页
                </Button>
              </div>
            </>
          ) : null}

          {intel.tab === 'investment-news' ? (
            <>
              <div className="intel-result-meta">
                公开 RSS 资讯 · {(intel.industries || []).length} 个赛道
              </div>
              <div className="intel-industry-tabs" role="group" aria-label="资讯赛道">
                {(intel.industries || []).map((ind) => (
                  <Button
                    key={ind.key}
                    variant={ind.key === intel.industry ? 'primary' : 'secondary'}
                    size="sm"
                    className={ind.key === intel.industry ? 'active' : undefined}
                    pressed={ind.key === intel.industry}
                    data-intel-action="industry"
                    data-id={ind.key}
                    onClick={() => props.onIntelAction?.('industry', ind.key)}
                  >
                    {ind.name} <span>{ind.total}</span>
                  </Button>
                ))}
              </div>
              <div className="intel-filters">
                <label className="intel-search">
                  关键词
                  <input
                    id="intel-query"
                    data-intel-query=""
                    type="search"
                    value={intel.query}
                    placeholder="搜索标题、来源或内容"
                    onChange={(e) => props.onIntelFilterChange?.({ query: e.currentTarget.value })}
                  />
                </label>
              </div>
              <div className="intel-article-grid">
                {visibleArticles.length ? (
                  visibleArticles.map((art, idx) => {
                    const artUrl = sanitizeHref(art.url);
                    return (
                      <article
                        key={art.id || `radar-${idx}`}
                        className="intel-article"
                        data-intel-article={art.id || String(idx)}
                      >
                        <div className="intel-item-meta">
                          <span>{art.source || '公开来源'}</span>
                          {art.time ? <time>{art.time}</time> : null}
                        </div>
                        {art.title ? <h3>{art.title}</h3> : null}
                        {art.summary || art.content ? <p>{art.summary || art.content}</p> : null}
                        {artUrl ? (
                          <a className="intel-source-link" href={artUrl} {...safeExternalProps(artUrl)}>
                            查看原文 ↗
                          </a>
                        ) : null}
                      </article>
                    );
                  })
                ) : (
                  <div className="intel-empty">
                    <p>当前条件下暂无资讯。</p>
                  </div>
                )}
              </div>
              {(intel.articles || []).length > (intel.limit || 20) ? (
                <Button
                  variant="secondary"
                  className="intel-more"
                  data-intel-action="more"
                  onClick={() => props.onIntelAction?.('more')}
                >
                  加载更多 · 还有 {(intel.articles || []).length - (intel.limit || 20)} 条
                </Button>
              ) : null}
            </>
          ) : null}

          {intel.tab === 'wsc' ? (
            <>
              <div className="intel-result-meta">
                华尔街见闻 · 重要快讯 · {(intel.articles || []).length} 条
              </div>
              <div className="intel-feed">
                {(intel.articles || []).length ? (
                  (intel.articles || []).map((art, idx) => {
                    const artUrl = sanitizeHref(art.url);
                    return (
                      <article
                        key={art.id || `wsc-${idx}`}
                        className="intel-article"
                        data-intel-article={art.id || String(idx)}
                      >
                        <div className="intel-item-meta">
                          <span>{art.source || '华尔街见闻'}</span>
                          {art.time ? <time>{art.time}</time> : null}
                        </div>
                        {art.title ? <h3>{art.title}</h3> : null}
                        {art.summary || art.content ? <p>{art.summary || art.content}</p> : null}
                        {artUrl ? (
                          <a className="intel-source-link" href={artUrl} {...safeExternalProps(artUrl)}>
                            查看原文 ↗
                          </a>
                        ) : null}
                      </article>
                    );
                  })
                ) : (
                  <div className="intel-empty">
                    <p>暂无见闻快讯。</p>
                  </div>
                )}
              </div>
              {intel.hasMoreWsc ? (
                <Button
                  variant="secondary"
                  className="intel-more"
                  data-intel-action="wsc-more"
                  disabled={Boolean(props.loading)}
                  onClick={() => props.onIntelAction?.('wsc-more')}
                >
                  {props.loading ? '读取中…' : '加载更多快讯'}
                </Button>
              ) : null}
            </>
          ) : null}

          {intel.tab === 'social' ? (
            <>
              <div className="intel-result-meta">
                {(intel.accounts || []).length} 个已有账号 · {(intel.articles || []).length} 条公开内容
              </div>
              <div className="intel-filters">
                <label className="intel-search">
                  关键词
                  <input
                    id="intel-query"
                    data-intel-query=""
                    type="search"
                    value={intel.query}
                    placeholder="搜索标题、来源或内容"
                    onChange={(e) => props.onIntelFilterChange?.({ query: e.currentTarget.value })}
                  />
                </label>
                <label>
                  平台
                  <Select
                    id="intel-platform"
                    data-intel-filter="platform"
                    value={intel.platform}
                    onChange={(e) =>
                      props.onIntelFilterChange?.({ platform: e.currentTarget.value })
                    }
                  >
                    <option value="all">全部平台</option>
                    {(intel.platforms || []).map((p) => (
                      <option key={p.value} value={p.value}>
                        {p.label}
                      </option>
                    ))}
                  </Select>
                </label>
                <label>
                  账号
                  <Select
                    id="intel-account"
                    data-intel-filter="account"
                    value={intel.account}
                    onChange={(e) => props.onIntelFilterChange?.({ account: e.currentTarget.value })}
                  >
                    <option value="all">全部账号</option>
                    {(intel.accounts || []).map((a) => (
                      <option key={a.value} value={a.value}>
                        {a.label}
                      </option>
                    ))}
                  </Select>
                </label>
              </div>
              <div className="intel-feed">
                {visibleArticles.length ? (
                  visibleArticles.map((art, idx) => {
                    const artUrl = sanitizeHref(art.url);
                    return (
                      <article
                        key={art.id || `social-${idx}`}
                        className="intel-article"
                        data-intel-article={art.id || String(idx)}
                      >
                        <div className="intel-item-meta">
                          <span>{art.source || '公开来源'}</span>
                          {art.time ? <time>{art.time}</time> : null}
                        </div>
                        {art.title ? <h3>{art.title}</h3> : null}
                        {art.content || art.summary ? <p>{art.content || art.summary}</p> : null}
                        {artUrl ? (
                          <a className="intel-source-link" href={artUrl} {...safeExternalProps(artUrl)}>
                            查看原文 ↗
                          </a>
                        ) : null}
                      </article>
                    );
                  })
                ) : (
                  <div className="intel-empty">
                    <p>当前条件下暂无资讯。</p>
                  </div>
                )}
              </div>
              {(intel.totalCount ?? intel.articles?.length ?? 0) > visibleArticles.length ? (
                <Button
                  variant="secondary"
                  size="sm"
                  data-intel-action="more"
                  onClick={() => props.onIntelAction?.('more')}
                >
                  加载更多
                </Button>
              ) : null}
            </>
          ) : null}

          {intel.tab === 'news' || intel.tab === 'filings' ? (
            <>
              <form
                className="intel-stock-form"
                data-intel-stock=""
                onSubmit={(e) => {
                  e.preventDefault();
                  props.onIntelStockSubmit?.(stockCodeDraft.trim());
                }}
              >
                <label htmlFor="intel-code">
                  A 股代码
                  <input
                    id="intel-code"
                    data-intel-code=""
                    name="code"
                    type="text"
                    inputMode="numeric"
                    maxLength={6}
                    placeholder="例如 600519"
                    value={stockCodeDraft}
                    onChange={(e) => setStockCodeDraft(e.currentTarget.value)}
                  />
                </label>
                <Button type="submit" variant="primary" disabled={Boolean(props.loading)}>
                  查询{intel.tab === 'filings' ? '公告' : '新闻'}
                </Button>
              </form>
              {intel.stockError ? <StatusBanner tone="danger">{intel.stockError}</StatusBanner> : null}
              <div className="intel-feed">
                {visibleArticles.length ? (
                  visibleArticles.map((art, idx) => {
                    const artUrl = sanitizeHref(art.url);
                    return (
                      <article
                        key={art.id || `stock-${idx}`}
                        className="intel-article"
                        data-intel-article={art.id || String(idx)}
                      >
                        <div className="intel-item-meta">
                          <span>{art.source || '公开来源'}</span>
                          {art.time ? <time>{art.time}</time> : null}
                        </div>
                        {art.title ? <h3>{art.title}</h3> : null}
                        {art.content || art.summary ? <p>{art.content || art.summary}</p> : null}
                        {artUrl ? (
                          <a className="intel-source-link" href={artUrl} {...safeExternalProps(artUrl)}>
                            查看原文 ↗
                          </a>
                        ) : null}
                      </article>
                    );
                  })
                ) : (
                  <div className="intel-empty">
                    <p>输入六位 A 股代码，读取该股票的公开资讯。</p>
                  </div>
                )}
              </div>
              {(intel.totalCount ?? intel.articles?.length ?? 0) > visibleArticles.length ? (
                <Button
                  variant="secondary"
                  size="sm"
                  data-intel-action="more"
                  onClick={() => props.onIntelAction?.('more')}
                >
                  加载更多
                </Button>
              ) : null}
            </>
          ) : null}

          {intel.tab === 'events' ? (
            <section className="intel-section">
              <div className="section-heading">
                <h2>事件概率</h2>
                <span className="muted small">全球宏观预期概率 · 后续接入</span>
              </div>
              <div className="intel-empty">
                <ShellIcon name="search" />
                <p>该数据源规划中，可先浏览事件总览或公开资讯。</p>
              </div>
            </section>
          ) : null}
        </div>

        {intel.detail ? (
          <IntelDetailDrawer
            detail={intel.detail}
            onClose={() => props.onIntelAction?.('close')}
            onRetry={() => props.onIntelAction?.('detail-retry')}
            onHandoff={(id) => props.onIntelAction?.('handoff', id)}
          />
        ) : null}
      </div>

      <footer className="intel-footer">
        数据来自 Golddata / Vibe-Research · 时间按北京时间显示 · 仅展示现有资讯与分析
      </footer>
    </div>
  );
}

function toLocalDatetimeInput(value?: string): string {
  if (!value) return '';
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return value.slice(0, 23);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, -1);
}


interface HotThemeEnrichment {
  theme_id: string;
  theme_name: string;
  query_keyword?: string;
  retrieved_at?: string;
  stale?: boolean;
  zhiqiu_status?: { state: string; message: string };
  sell_side_reports?: Array<{
    id?: string;
    title: string;
    broker?: string;
    author?: string;
    published_at?: string;
    summary?: string;
    kind?: string;
  }>;
  wechat_articles?: Array<{
    id?: string;
    title: string;
    account?: string;
    published_at?: string;
    summary?: string;
    url?: string | null;
  }>;
  consensus?: Array<{
    symbol: string;
    name: string;
    broker?: string;
    rating?: string;
    target_price?: number | null;
    eps_fy1?: number | null;
    published_at?: string;
    title?: string;
  }>;
}

interface TrackedThemeItem {
  theme_id: string;
  name: string;
  added_at?: string;
  baseline_return_5d?: number | null;
  baseline_doc_count?: number;
  current_return_5d?: number | null;
  delta_return_5d?: number | null;
  delta_doc_count?: number;
}

interface RemoteAihotDigest {
  kind: 'daily' | 'weekly' | 'monthly';
  date?: string | null;
  retrieved_at?: string;
  aihot_url?: string;
  lead?: { title?: string; summary?: string };
  sections?: Array<{
    label: string;
    items: Array<{
      id?: string;
      title: string;
      summary?: string;
      source_name?: string;
      original_url?: string | null;
      aihot_url?: string | null;
    }>;
  }>;
  flashes?: Array<{
    id?: string;
    title: string;
    summary?: string;
    original_url?: string | null;
    aihot_url?: string | null;
  }>;
}

interface RemoteAihotStory {
  story_id: string;
  title: string;
  digest?: string;
  why_hot?: string;
  latest_at?: string | null;
  aihot_url?: string;
  timeline?: Array<{
    title: string;
    summary?: string;
    published_at?: string | null;
    source_name?: string;
    original_url?: string | null;
  }>;
}

function buildHotClusterHarnessPrompt(
  cluster: HotInsightCluster,
  enrichment?: HotThemeEnrichment | null,
): string {
  const stage = cluster.tradingStage;
  const lines = [
    `请对热点主线「${cluster.name}」进行买方四维深度推演与预期差核验：`,
    `- 热点标题：${cluster.title}`,
    `- 催化热度：${cluster.heatScore} · 证据支撑：${cluster.supportLevel || '中'}${stage ? ` · 交易阶段：${stage.label}（${stage.reason || ''}）` : ''}`,
    `- 核心买方逻辑：${cluster.thesis}`,
  ];
  if (cluster.recentChange && cluster.recentChange !== cluster.thesis) {
    lines.push(`- 最新边际变化：${cluster.recentChange}`);
  }
  if (stage?.industryName) {
    const qParts = [
      `对应行业：${stage.industryName}`,
      stage.crowdingLabel ? `拥挤度：${stage.crowdingLabel}${stage.crowdingPct != null ? `(${stage.crowdingPct}%)` : ''}` : '',
      stage.trendLabel ? `趋势：${stage.trendLabel}` : '',
      stage.pe != null ? `PE：${stage.pe}` : '',
    ].filter(Boolean);
    lines.push(`- 量化温度：${qParts.join(' · ')}`);
  }
  if (cluster.chainRaw) lines.push(`- 产业链传导：${cluster.chainRaw}`);
  if (cluster.beneficiaries.length) {
    lines.push(
      `- 核心受益标的：${cluster.beneficiaries.slice(0, 5).map((b) => `${b.name}(${b.symbol})`).join('、')}`,
    );
  }
  if (enrichment?.consensus?.length) {
    lines.push(
      `- 卖方最新预期/评级：${enrichment.consensus
        .slice(0, 4)
        .map(
          (c) =>
            `${c.name}(${c.symbol}) ${c.broker || ''} ${c.rating || ''}${c.target_price != null ? ` 目标价${c.target_price}` : ''}`,
        )
        .join('；')}`,
    );
  }
  if (cluster.divergences.length) {
    lines.push(
      `- 核心分歧与反证：${cluster.divergences
        .slice(0, 3)
        .map((d) => `[${d.kind === 'counter' ? '反证' : d.kind === 'support' ? '支撑' : '待验'}] ${d.thesis}`)
        .join('；')}`,
    );
  }
  if (cluster.milestones.length) {
    lines.push(`- 关键验证里程碑：${cluster.milestones.slice(0, 3).map((m) => m.event).join('；')}`);
  }
  if (cluster.recentFlashes?.length) {
    lines.push(
      `- 近24h实时电报：${cluster.recentFlashes
        .slice(0, 3)
        .map((f) => `${f.title}（${f.source || '快讯'}）`)
        .join('；')}`,
    );
  }
  lines.push('请结合最新研报、一致预期变动、行业拥挤度与证伪条件，给出买卖赔率判断与受益标的弹性排序。');
  return lines.join('\n');
}

function stripHotTitlePrefix(name?: string, title?: string): string {
  const cleanTitle = (title || '').trim();
  const cleanName = (name || '').trim();
  if (!cleanTitle || !cleanName) return cleanTitle;
  const prefixes = [`${cleanName}：`, `${cleanName}:`, `${cleanName} - `, `${cleanName}—`];
  for (const prefix of prefixes) {
    if (cleanTitle.startsWith(prefix)) {
      return cleanTitle.slice(prefix.length).trim() || cleanTitle;
    }
  }
  return cleanTitle;
}

function HotMicroSparkline({ points, tone }: { points?: number[]; tone?: string }) {
  if (!points || points.length < 2) return null;
  const min = Math.min(...points);
  const max = Math.max(...points);
  const span = Math.max(0.5, max - min);
  const w = 48;
  const h = 16;
  const coords = points.map((v, idx) => {
    const x = 2 + (idx / (points.length - 1)) * (w - 4);
    const y = h - 2.5 - ((v - min) / span) * (h - 5);
    return { x: Number(x.toFixed(1)), y: Number(y.toFixed(1)) };
  });
  const d = coords.map((pt, i) => `${i === 0 ? 'M' : 'L'}${pt.x},${pt.y}`).join(' ');
  const last = coords[coords.length - 1];
  const colorClass = tone === 'up' ? 'is-up' : tone === 'down' ? 'is-down' : 'is-flat';
  return (
    <svg
      className={`rwb-hot-sparkline ${colorClass}`}
      viewBox={`0 0 ${w} ${h}`}
      aria-hidden="true"
    >
      <path d={d} />
      <circle cx={last.x} cy={last.y} r="1.6" />
    </svg>
  );
}

function buildHotMorningBriefPrompt(
  clusters: HotInsightCluster[],
  briefings: HotInsightBriefing[],
): string {
  const sweetSpots = clusters
    .filter(
      (c) =>
        c.tradingStage?.code === 'catalyst_start' ||
        ((c.tradingStage?.crowdingPct ?? 50) < 50 && (c.market?.return5d ?? 0) >= 0),
    )
    .slice(0, 5);
  const topActive = clusters.slice(0, 6);
  const pulseThemes = [...clusters]
    .filter((c) => (c.recentFlashCount || 0) > 0)
    .sort((a, b) => (b.recentFlashCount || 0) - (a.recentFlashCount || 0))
    .slice(0, 4);
  const daily = briefings.find((b) => b.id === 'daily_reading')?.items?.slice(0, 3) || [];

  const lines: string[] = [
    '请基于以下全市场 27 条主线全景数据、行业拥挤度与近 24h 实时电报，生成一份买方投研晨会纪要（含：今日资金格局判断、低拥挤甜点主线赔率排序、高位拥挤风险提示与核心受益标的观察清单）：',
  ];
  if (sweetSpots.length) {
    lines.push(
      `\n【低拥挤 / 催化启动甜点区】\n${sweetSpots
        .map(
          (c) =>
            `- ${c.name}（${c.tradingStage?.label || ''} · 5日 ${formatPctChip(c.market?.return5d)?.text || '—'} · ${c.tradingStage?.industryName || ''}拥挤${c.tradingStage?.crowdingPct != null ? `${Math.round(c.tradingStage.crowdingPct)}%` : '—'}）：${c.thesis}`,
        )
        .join('\n')}`,
    );
  }
  lines.push(
    `\n【全市场 Top 热点主线】\n${topActive
      .map(
        (c) =>
          `- #${c.rank} ${c.name}（${c.tradingStage?.label || ''} · 5日 ${formatPctChip(c.market?.return5d)?.text || '—'} · 20日 ${formatPctChip(c.market?.return20d)?.text || '—'} · 拥挤${c.tradingStage?.crowdingPct != null ? `${Math.round(c.tradingStage.crowdingPct)}%` : '—'} ${c.tradingStage?.crowdingDirection || ''}）`,
      )
      .join('\n')}`,
  );
  if (pulseThemes.length) {
    lines.push(
      `\n【24h 快讯异动脉冲】\n${pulseThemes
        .map((c) => `- ${c.name}（+${c.recentFlashCount} 条电报）：${c.recentFlashes?.[0]?.title || ''}`)
        .join('\n')}`,
    );
  }
  if (daily.length) {
    lines.push(
      `\n【全球精选研读】\n${daily.map((it) => `- ${it.title}${it.kind ? `（${it.kind}）` : ''}`).join('\n')}`,
    );
  }
  return lines.join('\n');
}

function buildHotComparePrompt(selected: HotInsightCluster[]): string {
  const lines = [
    `请作为买方策略与行业联合研究员，对以下 ${selected.length} 条主线做横向赔率、胜率、拥挤度与催化兑现节奏对比，并给出优先配置排序：`,
  ];
  for (const c of selected) {
    lines.push(
      `\n### ${c.name}（#${c.rank} · ${c.tradingStage?.label || ''}）`,
      `- 行情与拥挤度：5日 ${formatPctChip(c.market?.return5d)?.text || '—'} / 20日 ${formatPctChip(c.market?.return20d)?.text || '—'} / 超额 ${formatPctChip(c.market?.excess5d)?.text || '—'} / ${c.tradingStage?.industryName || ''}拥挤 ${c.tradingStage?.crowdingPct != null ? `${Math.round(c.tradingStage.crowdingPct)}%` : '—'}（${c.tradingStage?.crowdingDirection || ''}）`,
      `- 核心买方逻辑：${c.thesis}`,
      `- 核心标的：${c.beneficiaries.slice(0, 4).map((b) => `${b.name}(${b.symbol})`).join('、') || '无'}`,
      `- 关键反证/分歧：${c.divergences.slice(0, 2).map((d) => d.thesis).join('；') || '待补充'}`,
    );
  }
  return lines.join('\n');
}

function HotOverviewVisual({
  clusters,
  activeStageFilter,
  chartMode,
  onChartModeChange,
  metric,
  onMetricChange,
  onSelectCluster,
  onCollapse,
}: {
  clusters: HotInsightCluster[];
  activeStageFilter: string;
  chartMode: 'quadrant' | 'heatmap';
  onChartModeChange: (next: 'quadrant' | 'heatmap') => void;
  metric: 'return5d' | 'excess5d';
  onMetricChange: (next: 'return5d' | 'excess5d') => void;
  onSelectCluster: (cluster: HotInsightCluster) => void;
  onCollapse: () => void;
}) {
  const [hoveredId, setHoveredId] = useState<string | null>(null);

  const sorted = useMemo(() => {
    return [...clusters].sort((a, b) => {
      const av =
        metric === 'excess5d'
          ? (a.market?.excess5d ?? a.market?.return5d ?? -999)
          : (a.market?.return5d ?? -999);
      const bv =
        metric === 'excess5d'
          ? (b.market?.excess5d ?? b.market?.return5d ?? -999)
          : (b.market?.return5d ?? -999);
      return bv - av;
    });
  }, [clusters, metric]);

  const upCount = sorted.filter((c) => {
    const v = metric === 'excess5d' ? (c.market?.excess5d ?? c.market?.return5d) : c.market?.return5d;
    return typeof v === 'number' && v > 0;
  }).length;
  const downCount = sorted.filter((c) => {
    const v = metric === 'excess5d' ? (c.market?.excess5d ?? c.market?.return5d) : c.market?.return5d;
    return typeof v === 'number' && v < 0;
  }).length;

  // Compute full-width collision-free 4-quadrant bubble coordinates & non-overlapping label slots
  const quadrantData = useMemo(() => {
    const rawVals = clusters.map((c) =>
      metric === 'excess5d' ? (c.market?.excess5d ?? c.market?.return5d ?? 0) : (c.market?.return5d ?? 0),
    );
    const maxAbs = Math.max(8, ...rawVals.map((v) => Math.abs(v)));
    const yBound = Math.min(24, Math.ceil(maxAbs / 4) * 4);

    // Group by rounded crowding bucket so identical CITIC industries fan out cleanly inside their own quadrant
    const bucketMap = new Map<number, HotInsightCluster[]>();
    for (const c of clusters) {
      const b = Math.round((c.tradingStage?.crowdingPct ?? 48) / 4) * 4;
      const list = bucketMap.get(b) || [];
      list.push(c);
      bucketMap.set(b, list);
    }
    for (const list of bucketMap.values()) {
      list.sort((a, b) => (a.market?.return20d ?? 0) - (b.market?.return20d ?? 0));
    }

    type Node = {
      cluster: HotInsightCluster;
      x: number;
      y: number;
      minX: number;
      maxX: number;
      minY: number;
      maxY: number;
      size: number;
      val: number;
      crowd: number | null;
      tone: string;
      stageMatch: boolean;
      labelPos?: 'right' | 'left' | 'top' | 'bottom' | null;
    };

    const nodes: Node[] = clusters.map((c) => {
      const val =
        metric === 'excess5d'
          ? (c.market?.excess5d ?? c.market?.return5d ?? 0)
          : (c.market?.return5d ?? 0);
      const rawCrowd = c.tradingStage?.crowdingPct ?? null;
      const baseCrowd = rawCrowd ?? 48;
      const bucketKey = Math.round(baseCrowd / 4) * 4;
      const siblings = bucketMap.get(bucketKey) || [c];
      const sibIdx = siblings.indexOf(c);
      const sibSpan = Math.min(18, Math.max(0, (siblings.length - 1) * 3.8));
      const sibOffset =
        siblings.length > 1 ? -sibSpan / 2 + (sibIdx / (siblings.length - 1)) * sibSpan : 0;

      // Strictly lock each bubble to its true quadrant side so relaxation never lies about quadrant
      const isRightHalf = baseCrowd >= 50;
      const isTopHalf = val >= 0;
      const minX = isRightHalf ? 53 : 5;
      const maxX = isRightHalf ? 95 : 47;
      const minY = isTopHalf ? 12 : 55;
      const maxY = isTopHalf ? 45 : 88;

      const rawX = Math.max(minX, Math.min(maxX, baseCrowd + sibOffset));
      const clampedVal = Math.max(-yBound, Math.min(yBound, val));
      const normY = 50 - (clampedVal / yBound) * 38;
      const rawY = Math.max(minY, Math.min(maxY, normY));

      const size = Math.round(
        Math.max(
          9,
          Math.min(17, 8 + Math.log10((c.docCount || 0) + 1) * 3.2 + ((c.recentFlashCount || 0) > 0 ? 1.5 : 0)),
        ),
      );
      return {
        cluster: c,
        x: rawX,
        y: rawY,
        minX,
        maxX,
        minY,
        maxY,
        size,
        val,
        crowd: rawCrowd,
        tone: c.tradingStage?.tone || 'slate',
        stageMatch: activeStageFilter === 'all' || c.tradingStage?.code === activeStageFilter,
        labelPos: null,
      };
    });

    // 32 iterations of gentle deterministic 2D repulsion to guarantee zero stacked bubbles
    const minDx = 4.0;
    const minDy = 10.5;
    for (let iter = 0; iter < 32; iter++) {
      for (let i = 0; i < nodes.length; i++) {
        for (let j = i + 1; j < nodes.length; j++) {
          const a = nodes[i];
          const b = nodes[j];
          const dx = b.x - a.x;
          const dy = b.y - a.y;
          const nx = dx / minDx;
          const ny = dy / minDy;
          const dist2 = nx * nx + ny * ny;
          if (dist2 < 1.0) {
            const dist = Math.sqrt(dist2) || 0.01;
            const push = (1.0 - dist) * 0.42;
            const ux = dist2 < 0.0001 ? ((i % 2 === 0 ? 1 : -1) * 0.8) : nx / dist;
            const uy = dist2 < 0.0001 ? ((j % 2 === 0 ? 1 : -1) * 0.6) : ny / dist;
            a.x = Math.max(a.minX, Math.min(a.maxX, a.x - ux * minDx * push));
            b.x = Math.max(b.minX, Math.min(b.maxX, b.x + ux * minDx * push));
            a.y = Math.max(a.minY, Math.min(a.maxY, a.y - uy * minDy * push));
            b.y = Math.max(b.minY, Math.min(b.maxY, b.y + uy * minDy * push));
          }
        }
      }
    }

    // Reserve corner boxes for quadrant titles + place up to 11 crisp non-overlapping labels
    type Box = { x1: number; x2: number; y1: number; y2: number };
    const occupied: Box[] = [
      { x1: 0, x2: 20, y1: 0, y2: 14 }, // top-left corner label
      { x1: 80, x2: 100, y1: 0, y2: 14 }, // top-right corner label
      { x1: 0, x2: 20, y1: 86, y2: 100 }, // bottom-left corner label
      { x1: 80, x2: 100, y1: 86, y2: 100 }, // bottom-right corner label
    ];
    for (const n of nodes) {
      occupied.push({ x1: n.x - 1.6, x2: n.x + 1.6, y1: n.y - 4.2, y2: n.y + 4.2 });
    }
    const intersects = (a: Box, b: Box) => !(a.x2 < b.x1 || a.x1 > b.x2 || a.y2 < b.y1 || a.y1 > b.y2);

    // Balanced quadrant label quota: guarantee Sweet-Spot (TL) & Catalyst-Start get labeled first
    const scoreNode = (n: Node) =>
      (n.cluster.tradingStage?.code === 'catalyst_start' ? 28 : 0) +
      (n.cluster.isTradingActive ? 14 : 0) +
      n.cluster.heatScore +
      Math.abs(n.val) * 1.4;

    const tlNodes = nodes.filter((n) => n.stageMatch && n.x < 50 && n.y < 50).sort((a, b) => scoreNode(b) - scoreNode(a));
    const trNodes = nodes.filter((n) => n.stageMatch && n.x >= 50 && n.y < 50).sort((a, b) => scoreNode(b) - scoreNode(a));
    const blNodes = nodes.filter((n) => n.stageMatch && n.x < 50 && n.y >= 50).sort((a, b) => scoreNode(b) - scoreNode(a));
    const brNodes = nodes.filter((n) => n.stageMatch && n.x >= 50 && n.y >= 50).sort((a, b) => scoreNode(b) - scoreNode(a));

    const tryPlaceLabel = (n: Node): boolean => {
      if (n.labelPos) return false;
      const charCount = Math.min(8, n.cluster.name.length);
      const w = Math.max(6.2, charCount * 1.3 + 1.6);
      const h = 7.2;
      const candidates: { pos: 'right' | 'left' | 'top' | 'bottom'; box: Box }[] = [
        { pos: 'right', box: { x1: n.x + 1.9, x2: n.x + 1.9 + w, y1: n.y - h / 2, y2: n.y + h / 2 } },
        { pos: 'left', box: { x1: n.x - 1.9 - w, x2: n.x - 1.9, y1: n.y - h / 2, y2: n.y + h / 2 } },
        { pos: 'top', box: { x1: n.x - w / 2, x2: n.x + w / 2, y1: n.y - 4.6 - h, y2: n.y - 4.6 } },
        { pos: 'bottom', box: { x1: n.x - w / 2, x2: n.x + w / 2, y1: n.y + 4.6, y2: n.y + 4.6 + h } },
      ];
      for (const cand of candidates) {
        const b = cand.box;
        if (b.x1 < 1 || b.x2 > 99 || b.y1 < 2 || b.y2 > 96) continue;
        if (!occupied.some((o) => intersects(o, b))) {
          n.labelPos = cand.pos;
          occupied.push(b);
          return true;
        }
      }
      return false;
    };

    let placedCount = 0;
    const quadrantPlan: Array<{ list: Node[]; quota: number }> = [
      { list: tlNodes, quota: 4 },
      { list: trNodes, quota: 3 },
      { list: blNodes, quota: 2 },
      { list: brNodes, quota: 3 },
    ];
    for (const q of quadrantPlan) {
      let qPlaced = 0;
      for (const n of q.list) {
        if (qPlaced >= q.quota || placedCount >= 12) break;
        if (tryPlaceLabel(n)) {
          qPlaced += 1;
          placedCount += 1;
        }
      }
    }
    // Backfill remaining slots up to 12 across all remaining nodes
    if (placedCount < 12) {
      const rest = [...nodes].filter((n) => n.stageMatch && !n.labelPos).sort((a, b) => scoreNode(b) - scoreNode(a));
      for (const n of rest) {
        if (placedCount >= 12) break;
        if (tryPlaceLabel(n)) placedCount += 1;
      }
    }

    return { nodes, yBound };
  }, [clusters, metric, activeStageFilter]);

  const hoveredNode = hoveredId
    ? quadrantData.nodes.find((n) => n.cluster.id === hoveredId) || null
    : null;

  return (
    <section className="rwb-hot-heatmap-band" aria-label="全市场主线全景视图">
      <div className="rwb-hot-heatmap-head">
        <div className="rwb-hot-radar-title-group">
          <div className="rwb-intel-mode-switch" role="group" aria-label="全景图类型">
            <button
              type="button"
              className={`rwb-intel-mode-btn${chartMode === 'quadrant' ? ' is-active' : ''}`}
              aria-pressed={chartMode === 'quadrant'}
              onClick={() => onChartModeChange('quadrant')}
            >
              拥挤度四象限
            </button>
            <button
              type="button"
              className={`rwb-intel-mode-btn${chartMode === 'heatmap' ? ' is-active' : ''}`}
              aria-pressed={chartMode === 'heatmap'}
              onClick={() => onChartModeChange('heatmap')}
            >
              动量热力图
            </button>
          </div>
          <span className="rwb-hot-heatmap-breadth">
            <b className="is-up">{upCount} 涨</b>
            <span aria-hidden="true">/</span>
            <b className="is-down">{downCount} 跌</b>
          </span>
        </div>
        <div className="rwb-hot-radar-controls">
          <div className="rwb-intel-mode-switch" role="group" aria-label="纵轴指标">
            <button
              type="button"
              className={`rwb-intel-mode-btn${metric === 'return5d' ? ' is-active' : ''}`}
              aria-pressed={metric === 'return5d'}
              onClick={() => onMetricChange('return5d')}
            >
              5日涨跌
            </button>
            <button
              type="button"
              className={`rwb-intel-mode-btn${metric === 'excess5d' ? ' is-active' : ''}`}
              aria-pressed={metric === 'excess5d'}
              onClick={() => onMetricChange('excess5d')}
            >
              5日超额
            </button>
          </div>
          <button
            type="button"
            className="rwb-hot-radar-toggle"
            onClick={onCollapse}
            title="收起全景图"
          >
            收起
          </button>
        </div>
      </div>

      {chartMode === 'quadrant' ? (
        <div className="rwb-hot-quad-wrap">
          <div className="rwb-hot-quad-canvas" role="img" aria-label="主线拥挤度与动量四象限分布">
            <div className="rwb-hot-quad-bg-sweet" aria-hidden="true" />
            <div className="rwb-hot-quad-bg-caution" aria-hidden="true" />
            <div className="rwb-hot-quad-axis-x" aria-hidden="true" />
            <div className="rwb-hot-quad-axis-y" aria-hidden="true" />

            <span className="rwb-hot-quad-corner is-tl is-sweet">低拥挤 · 动量甜点区</span>
            <span className="rwb-hot-quad-corner is-tr">高拥挤 · 趋势 / 分歧</span>
            <span className="rwb-hot-quad-corner is-bl">低拥挤 · 左侧观察</span>
            <span className="rwb-hot-quad-corner is-br">高拥挤 · 拥挤回撤</span>

            <span className="rwb-hot-quad-tick is-y-top">+{quadrantData.yBound}%</span>
            <span className="rwb-hot-quad-tick is-y-mid">0%</span>
            <span className="rwb-hot-quad-tick is-y-bot">-{quadrantData.yBound}%</span>

            {quadrantData.nodes.map((n) => {
              const isHovered = hoveredId === n.cluster.id;
              const shortName =
                n.cluster.name.length > 8 ? `${n.cluster.name.slice(0, 7)}…` : n.cluster.name;
              const showLabel = isHovered || Boolean(n.labelPos);
              const labelDir = n.labelPos || (n.x > 75 ? 'left' : 'right');
              return (
                <button
                  key={n.cluster.id}
                  type="button"
                  className={`rwb-hot-qnode is-${n.tone}${n.stageMatch ? '' : ' is-dimmed'}${isHovered ? ' is-hovered' : ''}${n.cluster.isTradingActive ? ' is-active-signal' : ''}`}
                  style={{ left: `${n.x}%`, top: `${n.y}%` }}
                  aria-label={`${n.cluster.name} ${formatPctChip(n.val)?.text || ''}`}
                  onMouseEnter={() => setHoveredId(n.cluster.id)}
                  onMouseLeave={() => setHoveredId((prev) => (prev === n.cluster.id ? null : prev))}
                  onFocus={() => setHoveredId(n.cluster.id)}
                  onBlur={() => setHoveredId((prev) => (prev === n.cluster.id ? null : prev))}
                  onClick={() => onSelectCluster(n.cluster)}
                >
                  <span
                    className="rwb-hot-qnode-dot"
                    style={{ width: `${n.size / 16}rem`, height: `${n.size / 16}rem` }}
                  />
                  {showLabel ? (
                    <span className={`rwb-hot-qnode-label is-${labelDir}`}>{shortName}</span>
                  ) : null}
                </button>
              );
            })}
          </div>

          <div className="rwb-hot-quad-footer">
            {hoveredNode ? (
              <div className="rwb-hot-quad-status" role="status">
                <strong>{hoveredNode.cluster.name}</strong>
                {hoveredNode.cluster.tradingStage ? (
                  <span className={`rwb-hot-stage-pill is-${hoveredNode.cluster.tradingStage.tone}`}>
                    {hoveredNode.cluster.tradingStage.label}
                  </span>
                ) : null}
                <span>
                  5日{' '}
                  <b className={`is-${(hoveredNode.cluster.market?.return5d ?? 0) >= 0 ? 'up' : 'down'}`}>
                    {formatPctChip(hoveredNode.cluster.market?.return5d)?.text || '—'}
                  </b>
                </span>
                <span>
                  超额{' '}
                  <b className={`is-${(hoveredNode.cluster.market?.excess5d ?? 0) >= 0 ? 'up' : 'down'}`}>
                    {formatPctChip(hoveredNode.cluster.market?.excess5d)?.text || '—'}
                  </b>
                </span>
                <span>
                  {hoveredNode.cluster.tradingStage?.industryName || '行业'}{' '}
                  <b>{hoveredNode.crowd != null ? `${Math.round(hoveredNode.crowd)}%` : '—'}</b>
                </span>
                {hoveredNode.cluster.beneficiaries.length ? (
                  <span className="rwb-hot-quad-stocks">
                    {hoveredNode.cluster.beneficiaries
                      .slice(0, 2)
                      .map((b) => b.name)
                      .join(' · ')}
                  </span>
                ) : null}
                <span className="rwb-hot-quad-cta">点击拆解</span>
              </div>
            ) : (
              <div className="rwb-hot-quad-axis-labels">
                <span>低拥挤 0%</span>
                <span>拥挤度分位 50%</span>
                <span>高拥挤 100%</span>
              </div>
            )}
          </div>
        </div>
      ) : (
        <div className="rwb-hot-heatmap-grid">
          {sorted.map((c) => {
            const val =
              metric === 'excess5d'
                ? (c.market?.excess5d ?? c.market?.return5d ?? null)
                : (c.market?.return5d ?? null);
            const pct = formatPctChip(val);
            const absVal = typeof val === 'number' ? Math.abs(val) : 0;
            const level =
              typeof val !== 'number' || absVal < 0.05
                ? 'flat'
                : val > 0
                  ? absVal >= 5
                    ? 'up-3'
                    : absVal >= 2
                      ? 'up-2'
                      : 'up-1'
                  : absVal >= 8
                    ? 'down-3'
                    : absVal >= 3
                      ? 'down-2'
                      : 'down-1';
            const stageMatch =
              activeStageFilter === 'all' || c.tradingStage?.code === activeStageFilter;
            const crowdPct = c.tradingStage?.crowdingPct;
            const stageTone = c.tradingStage?.tone || 'slate';
            return (
              <button
                key={c.id}
                type="button"
                className={`rwb-hot-heat-tile is-${level}${stageMatch ? '' : ' is-dimmed'}`}
                title={`${c.name} · ${c.tradingStage?.label || ''} · ${c.tradingStage?.industryName || ''} ${crowdPct != null ? `拥挤度 ${Math.round(crowdPct)}%` : ''}`}
                onClick={() => onSelectCluster(c)}
              >
                <span className="rwb-hot-heat-tile-top">
                  <span className={`rwb-hot-stage-dot is-${stageTone}`} aria-hidden="true" />
                  <span className="rwb-hot-heat-tile-name">{c.name}</span>
                </span>
                <span className="rwb-hot-heat-tile-bottom">
                  <b className={pct ? `is-${pct.tone}` : undefined}>{pct?.text || '—'}</b>
                  {crowdPct != null ? (
                    <span className="rwb-hot-heat-tile-crowd">拥{Math.round(crowdPct)}%</span>
                  ) : null}
                </span>
              </button>
            );
          })}
        </div>
      )}
    </section>
  );
}

function HotWorkspaceView({ props }: { props: IntelWorkspaceProps }) {
  const hot = props.hot;
  const [engineMode, setEngineMode] = useState(() => Boolean(hot && hot.view !== 'events'));
  const [activeChannel, setActiveChannel] = useState<string>('全市场');
  const [activeStageFilter, setActiveStageFilter] = useState<string>('all');
  const [sortMode, setSortMode] = useState<'heat' | 'catalyst' | 'excess' | 'pulse'>('heat');
  const [viewMode, setViewMode] = useState<'cards' | 'table'>('cards');
  const [radarOpen, setRadarOpen] = useState<boolean>(true);
  const [chartMode, setChartMode] = useState<'quadrant' | 'heatmap'>('quadrant');
  const [radarMetric, setRadarMetric] = useState<'return5d' | 'excess5d'>('return5d');
  const [expandedFlashId, setExpandedFlashId] = useState<string | null>(null);
  const [sidebarTab, setSidebarTab] = useState<string>('daily_reading');
  const [compareIds, setCompareIds] = useState<string[]>([]);
  const [compareDrawerOpen, setCompareDrawerOpen] = useState<boolean>(false);
  const [clusterQuery, setClusterQuery] = useState<string>('');
  const [selectedClusterId, setSelectedClusterId] = useState<string | null>(() => {
    if (typeof window === 'undefined') return null;
    const hash = window.location?.hash || '';
    const qIdx = hash.indexOf('?');
    if (qIdx < 0) return null;
    return new URLSearchParams(hash.slice(qIdx + 1)).get('theme');
  });
  const [refKindFilter, setRefKindFilter] = useState<string>('全部');
  const [detailRightTab, setDetailRightTab] = useState<'events' | 'reports' | 'wechat'>('events');
  const [trackedMap, setTrackedMap] = useState<Record<string, TrackedThemeItem>>({});
  const [trackingBusyId, setTrackingBusyId] = useState<string | null>(null);
  const [enrichmentMap, setEnrichmentMap] = useState<
    Record<string, { loading: boolean; data: HotThemeEnrichment | null; error: string }>
  >({});
  const [aihotDrawer, setAihotDrawer] = useState<{
    open: boolean;
    mode: 'digest' | 'story';
    kind: 'daily' | 'weekly' | 'monthly';
    loading: boolean;
    digest: RemoteAihotDigest | null;
    story: RemoteAihotStory | null;
    error: string;
  }>({
    open: false,
    mode: 'digest',
    kind: 'daily',
    loading: false,
    digest: null,
    story: null,
    error: '',
  });
  const [filterDraft, setFilterDraft] = useState({
    channelId: hot?.filters.channelId || '',
    sort: hot?.filters.sort || 'recent',
    q: hot?.filters.q || '',
    topic: hot?.filters.topic || '',
    institution: hot?.filters.institution || '',
    asset: hot?.filters.asset || '',
    from: hot?.filters.from || '',
    to: hot?.filters.to || '',
  });
  const [briefChannelId, setBriefChannelId] = useState(
    hot?.filters.channelId || hot?.channels[0]?.channelId || '',
  );
  const [researchQuestion, setResearchQuestion] = useState('');
  const [researchMode, setResearchMode] = useState<'fingpt' | 'claw'>('fingpt');
  const [selectedBriefMaterials, setSelectedBriefMaterials] = useState<string[]>([]);
  const [followForm, setFollowForm] = useState({
    kind: 'channel',
    target: '',
    name: '',
    reason: '',
  });
  const [channelForm, setChannelForm] = useState({
    channelId: hot?.editChannel || '',
    config: hot?.channelDraftJson || '{\n  "name": "新频道",\n  "topics": [],\n  "sourceIds": []\n}',
  });
  const [planForm, setPlanForm] = useState({
    name: '频道周期简报',
    channelId: hot?.filters.channelId || hot?.channels[0]?.channelId || '',
    firstRunAt: '',
    intervalSeconds: '86400',
    windowSeconds: '86400',
    maxEvents: '10',
    timezone: hot?.timezone || 'Asia/Shanghai',
    sort: 'importance',
    enabled: false,
    reason: '',
  });
  const [correctionForm, setCorrectionForm] = useState<{
    type: string;
    title: string;
    target: string;
    targetExpected: string;
    channelIds: string[];
    dates: string;
    reason: string;
  }>({
    type: 'title',
    title: hot?.detail?.title || '',
    target: '',
    targetExpected: '',
    channelIds: [],
    dates: '{"occurred":"","effective":""}',
    reason: '',
  });
  const [sourceDrafts, setSourceDrafts] = useState<
    Record<string, { enabled: string; frequencySeconds: string; useCatalog: boolean; reason: string }>
  >({});

  useEffect(() => {
    setBriefChannelId((prev) =>
      hot?.channels.some((c) => c.channelId === prev)
        ? prev
        : hot?.filters.channelId || hot?.channels[0]?.channelId || '',
    );
  }, [hot?.filters.channelId, hot?.channels]);

  useEffect(() => {
    const defaultChannel = hot?.filters.channelId || hot?.channels[0]?.channelId || '';
    const defaultTimezone = hot?.timezone || 'Asia/Shanghai';
    const matchedPlan = hot?.editPlan
      ? (hot.plans || []).find((p) => p.planId === hot.editPlan)
      : undefined;
    const draft = hot?.planDraft || matchedPlan;
    if (draft || hot?.editPlan) {
      setPlanForm({
        name: String(draft?.name || '频道周期简报'),
        channelId: String(draft?.channelId || defaultChannel),
        firstRunAt: toLocalDatetimeInput(draft?.firstRunAt),
        intervalSeconds: String(draft?.intervalSeconds ?? 86400),
        windowSeconds: String(draft?.windowSeconds ?? 86400),
        maxEvents: String(draft?.maxEvents ?? 10),
        timezone: String(draft?.timezone || defaultTimezone),
        sort: String(draft?.sort || 'importance'),
        enabled: Boolean(draft?.enabled),
        reason: '',
      });
    } else {
      setPlanForm({
        name: '频道周期简报',
        channelId: defaultChannel,
        firstRunAt: '',
        intervalSeconds: '86400',
        windowSeconds: '86400',
        maxEvents: '10',
        timezone: defaultTimezone,
        sort: 'importance',
        enabled: false,
        reason: '',
      });
    }
  }, [hot?.editPlan, hot?.planDraft, hot?.plans, hot?.filters.channelId, hot?.channels, hot?.timezone]);

  useEffect(() => {
    setFilterDraft({
      channelId: hot?.filters.channelId || '',
      sort: hot?.filters.sort || 'recent',
      q: hot?.filters.q || '',
      topic: hot?.filters.topic || '',
      institution: hot?.filters.institution || '',
      asset: hot?.filters.asset || '',
      from: hot?.filters.from || '',
      to: hot?.filters.to || '',
    });
  }, [
    hot?.filters.channelId,
    hot?.filters.sort,
    hot?.filters.q,
    hot?.filters.topic,
    hot?.filters.institution,
    hot?.filters.asset,
    hot?.filters.from,
    hot?.filters.to,
  ]);

  useEffect(() => {
    setChannelForm({
      channelId: hot?.editChannel || '',
      config:
        hot?.channelDraftJson || '{\n  "name": "新频道",\n  "topics": [],\n  "sourceIds": []\n}',
    });
  }, [hot?.editChannel, hot?.channelDraftJson]);

  useEffect(() => {
    if (hot && hot.view !== 'events') {
      setEngineMode(true);
    }
  }, [hot?.view]);

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.addEventListener !== 'function') return undefined;
    const syncThemeFromHash = () => {
      const hash = window.location?.hash || '';
      const qIdx = hash.indexOf('?');
      if (qIdx < 0) return;
      const themeParam = new URLSearchParams(hash.slice(qIdx + 1)).get('theme');
      if (themeParam) {
        setEngineMode(false);
        setSelectedClusterId(themeParam);
      }
    };
    window.addEventListener('hashchange', syncThemeFromHash);
    return () => window.removeEventListener('hashchange', syncThemeFromHash);
  }, []);

  useEffect(() => {
    if (typeof fetch !== 'function') return undefined;
    let cancelled = false;
    void fetch('/api/research/hot/tracked', {
      credentials: 'same-origin',
      headers: { Accept: 'application/json' },
    })
      .then((res) => (res.ok ? res.json() : null))
      .then((json) => {
        if (cancelled || !json || !Array.isArray(json.items)) return;
        const map: Record<string, TrackedThemeItem> = {};
        for (const item of json.items as TrackedThemeItem[]) {
          if (item?.theme_id) map[item.theme_id] = item;
        }
        setTrackedMap(map);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [hot?.insights?.retrievedAt]);

  const loadThemeEnrichment = (themeId: string, forceRefresh = false) => {
    setEnrichmentMap((prev) => ({
      ...prev,
      [themeId]: {
        loading: true,
        data: prev[themeId]?.data || null,
        error: '',
      },
    }));
    void fetch(
      `/api/research/hot/insights/${encodeURIComponent(themeId)}/enrich?refresh=${forceRefresh ? 'true' : 'false'}`,
      { credentials: 'same-origin', headers: { Accept: 'application/json' } },
    )
      .then(async (res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return (await res.json()) as HotThemeEnrichment;
      })
      .then((data) => {
        setEnrichmentMap((prev) => ({
          ...prev,
          [themeId]: { loading: false, data, error: '' },
        }));
      })
      .catch(() => {
        setEnrichmentMap((prev) => ({
          ...prev,
          [themeId]: {
            loading: false,
            data: prev[themeId]?.data || null,
            error: '卖方增强资料加载失败，可稍后重试。',
          },
        }));
      });
  };

  useEffect(() => {
    if (!selectedClusterId) return;
    const existing = enrichmentMap[selectedClusterId];
    if (!existing) {
      loadThemeEnrichment(selectedClusterId, false);
    }
  }, [selectedClusterId]);

  const toggleTrackCluster = (cluster: HotInsightCluster) => {
    const isTracked = Boolean(trackedMap[cluster.id]);
    setTrackingBusyId(cluster.id);
    if (isTracked) {
      void fetch(`/api/research/hot/tracked/${encodeURIComponent(cluster.id)}`, {
        method: 'DELETE',
        credentials: 'same-origin',
        headers: { 'X-Research-User-Action': '?1' },
      })
        .then((res) => {
          if (!res.ok) throw new Error();
          setTrackedMap((prev) => {
            const next = { ...prev };
            delete next[cluster.id];
            return next;
          });
        })
        .catch(() => {})
        .finally(() => setTrackingBusyId(null));
    } else {
      void fetch('/api/research/hot/tracked', {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          'X-Research-User-Action': '?1',
        },
        body: JSON.stringify({
          theme_id: cluster.id,
          name: cluster.name,
          baseline_return_5d: cluster.market?.return5d ?? null,
          baseline_doc_count: cluster.docCount || 0,
          beneficiaries: cluster.beneficiaries.slice(0, 6).map((b) => ({
            symbol: b.symbol,
            name: b.name,
          })),
          milestones: cluster.milestones.slice(0, 4),
        }),
      })
        .then(async (res) => {
          if (!res.ok) throw new Error();
          const json = await res.json();
          if (json?.item?.theme_id) {
            setTrackedMap((prev) => ({ ...prev, [json.item.theme_id]: json.item }));
          }
        })
        .catch(() => {})
        .finally(() => setTrackingBusyId(null));
    }
  };

  const openAihotDigest = (kind: 'daily' | 'weekly' | 'monthly' = 'daily') => {
    setAihotDrawer({
      open: true,
      mode: 'digest',
      kind,
      loading: true,
      digest: null,
      story: null,
      error: '',
    });
    void fetch(`/api/research/hot/aihot/digest?kind=${kind}`, {
      credentials: 'same-origin',
      headers: { Accept: 'application/json' },
    })
      .then(async (res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return (await res.json()) as RemoteAihotDigest;
      })
      .then((digest) => {
        setAihotDrawer((prev) => ({ ...prev, loading: false, digest, error: '' }));
      })
      .catch(() => {
        setAihotDrawer((prev) => ({
          ...prev,
          loading: false,
          error: 'AIHOT 远程简报加载失败，请稍后重试。',
        }));
      });
  };

  const openAihotStory = (storyId: string) => {
    setAihotDrawer((prev) => ({
      ...prev,
      open: true,
      mode: 'story',
      loading: true,
      story: null,
      error: '',
    }));
    void fetch(`/api/research/hot/aihot/story/${encodeURIComponent(storyId)}`, {
      credentials: 'same-origin',
      headers: { Accept: 'application/json' },
    })
      .then(async (res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return (await res.json()) as RemoteAihotStory;
      })
      .then((story) => {
        setAihotDrawer((prev) => ({ ...prev, loading: false, story, error: '' }));
      })
      .catch(() => {
        setAihotDrawer((prev) => ({
          ...prev,
          loading: false,
          error: 'AIHOT 故事时间线加载失败，请稍后重试。',
        }));
      });
  };

  if (!hot) return null;

  const insights = hot.insights;
  const watchlistItems = hot.watchlistItems || [];
  const allClusters = insights?.clusters || [];
  const watchlistExactMatch = (c: HotInsightCluster): boolean => {
    if (!watchlistItems.length) return false;
    const benCodes = new Set(c.beneficiaries.map((b) => b.symbol.toUpperCase()));
    const benBases = new Set(c.beneficiaries.map((b) => b.symbol.split('.')[0].toUpperCase()));
    return watchlistItems.some((w) => {
      const norm = w.asset.toUpperCase();
      const base = norm.split('.')[0];
      return benCodes.has(norm) || (base.length >= 5 && benBases.has(base));
    });
  };
  const watchlistMatchCluster = (c: HotInsightCluster): boolean => {
    if (trackedMap[c.id]) return true;
    if (watchlistExactMatch(c)) return true;
    if (!watchlistItems.length) return false;
    const text = `${c.name} ${c.title} ${c.thesis} ${c.beneficiaries.map((b) => `${b.symbol} ${b.name}`).join(' ')}`.toLowerCase();
    return watchlistItems.some((w) => w.name.length >= 2 && text.includes(w.name.toLowerCase()));
  };
  const watchlistClusterCount = allClusters.filter(watchlistMatchCluster).length;
  const channelFilteredClusters = allClusters.filter((c) => {
    if (activeChannel === '自选' && !watchlistMatchCluster(c)) return false;
    if (
      activeChannel !== '全市场' &&
      activeChannel !== '自选' &&
      !c.channelBuckets.includes(activeChannel)
    ) {
      return false;
    }
    const q = clusterQuery.trim().toLowerCase();
    if (q) {
      const hay = `${c.name} ${c.title} ${c.thesis} ${c.chainRaw || ''} ${c.beneficiaries.map((b) => `${b.symbol} ${b.name}`).join(' ')}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
  const stageCounts = {
    catalyst_start: channelFilteredClusters.filter((c) => c.tradingStage?.code === 'catalyst_start').length,
    main_trend: channelFilteredClusters.filter((c) => c.tradingStage?.code === 'main_trend').length,
    high_divergence: channelFilteredClusters.filter((c) => c.tradingStage?.code === 'high_divergence').length,
    cooling: channelFilteredClusters.filter((c) => c.tradingStage?.code === 'cooling').length,
  };
  const filteredClusters = channelFilteredClusters
    .filter((c) => activeStageFilter === 'all' || c.tradingStage?.code === activeStageFilter)
    .sort((a, b) => {
      if (activeChannel === '自选') {
        const aTracked = trackedMap[a.id] ? 1 : 0;
        const bTracked = trackedMap[b.id] ? 1 : 0;
        if (aTracked !== bTracked) return bTracked - aTracked;
      }
      if (sortMode === 'catalyst') {
        const diff = (b.catalystPriority ?? 50) - (a.catalystPriority ?? 50);
        if (diff !== 0) return diff;
      } else if (sortMode === 'excess') {
        const aEx = a.market?.excess5d ?? a.market?.return5d ?? -999;
        const bEx = b.market?.excess5d ?? b.market?.return5d ?? -999;
        if (bEx !== aEx) return bEx - aEx;
      } else if (sortMode === 'pulse') {
        const diff = (b.recentFlashCount || 0) - (a.recentFlashCount || 0);
        if (diff !== 0) return diff;
      }
      return b.heatScore - a.heatScore;
    });
  const selectedCluster = selectedClusterId
    ? allClusters.find((c) => c.id === selectedClusterId) || null
    : null;
  const selectedEnrichment = selectedCluster ? enrichmentMap[selectedCluster.id] : undefined;
  const activeBriefings = useMemo(
    () => (insights?.briefings || []).filter((b) => (b.items?.length || 0) > 0),
    [insights?.briefings],
  );
  const resolvedSidebarBriefing = useMemo(() => {
    if (!activeBriefings.length) return null;
    return activeBriefings.find((b) => b.id === sidebarTab) || activeBriefings[0];
  }, [activeBriefings, sidebarTab]);
  const triggerHotHarness = (cluster: HotInsightCluster) => {
    if (typeof window === 'undefined' || typeof window.dispatchEvent !== 'function') return;
    const enrichData = enrichmentMap[cluster.id]?.data || null;
    window.dispatchEvent(
      new CustomEvent('rwb:harness-open', {
        detail: {
          groupId: mapDiscoveryCategoryToInstituteGroup(cluster.name || cluster.group),
          prompt: buildHotClusterHarnessPrompt(cluster, enrichData),
          statusMessage: `已带入热点主线「${cluster.name}」四维上下文到 Harness 深度推演（未自动发送）`,
        },
      }),
    );
  };
  const triggerQuickHarnessPrompt = (title: string, context: string, groupHint?: string) => {
    if (typeof window === 'undefined' || typeof window.dispatchEvent !== 'function') return;
    window.dispatchEvent(
      new CustomEvent('rwb:harness-open', {
        detail: {
          groupId: mapDiscoveryCategoryToInstituteGroup(groupHint || title),
          prompt: `请基于以下投研线索做买方影响评估与受益/受损标的拆解：\n- 线索标题：${title}\n- 关键内容：${context}\n请给出产业链传导路径、预期差及后续验证指标。`,
          statusMessage: `已带入「${title.slice(0, 20)}」到 Harness 推演（未自动发送）`,
        },
      }),
    );
  };
  const toggleCompareCluster = (themeId: string) => {
    setCompareIds((prev) => {
      if (prev.includes(themeId)) return prev.filter((id) => id !== themeId);
      if (prev.length >= 3) return [...prev.slice(1), themeId];
      return [...prev, themeId];
    });
  };
  const compareClusters = useMemo(
    () =>
      compareIds
        .map((id) => allClusters.find((c) => c.id === id))
        .filter((c): c is HotInsightCluster => Boolean(c)),
    [compareIds, allClusters],
  );
  const triggerMorningBriefHarness = () => {
    if (typeof window === 'undefined' || typeof window.dispatchEvent !== 'function') return;
    window.dispatchEvent(
      new CustomEvent('rwb:harness-open', {
        detail: {
          groupId: 'strategy',
          prompt: buildHotMorningBriefPrompt(allClusters, activeBriefings),
          statusMessage: '已打包今日全市场 27 条主线全景与甜点区到 Harness 晨会简报（未自动发送）',
        },
      }),
    );
  };
  const triggerCompareHarness = () => {
    if (typeof window === 'undefined' || typeof window.dispatchEvent !== 'function' || compareClusters.length < 2) return;
    window.dispatchEvent(
      new CustomEvent('rwb:harness-open', {
        detail: {
          groupId: 'strategy',
          prompt: buildHotComparePrompt(compareClusters),
          statusMessage: `已带入 ${compareClusters.map((c) => c.name).join(' vs ')} 横向赔率对比到 Harness（未自动发送）`,
        },
      }),
    );
  };

  const disabled = Boolean(props.busy || hot.pendingRequestId);
  const statusLabel =
    hot.statusState === 'initialized'
      ? '运行中'
      : hot.statusState === 'stopped'
        ? '已停止'
        : '尚未配置';

  const briefMaterials = (hot.brief?.events || []).flatMap((ev) => ev.reports || []);

  const renderDetailSection = (detail: HotEventDetailModel) => (
    <aside className="hot-detail">
      <header>
        <h2>{detail.title}</h2>
        <Button
          variant="ghost"
          size="sm"
          data-hot-action="close-detail"
          onClick={() => props.onHotAction?.('close-detail')}
        >
          关闭详情
        </Button>
      </header>
      <p className="small muted">
        观察截止 {detail.cutoff || '未知'} · 事件版本 {detail.revision}
      </p>
      <p>
        发生时间 {detail.occurredAt || '未知'} · 生效时间 {detail.effectiveAt || '未知'}
      </p>
      {detail.judgments.map((j, idx) => (
        <section key={`${j.channelId}-${idx}`}>
          <h3>{j.channelName || j.channelId}</h3>
          <dl className="hot-metrics">
            <div>
              <dt>相关性</dt>
              <dd>{j.relevance ?? '—'}</dd>
            </div>
            <div>
              <dt>研究重要性</dt>
              <dd>{j.importance ?? '—'}</dd>
            </div>
            <div>
              <dt>传播热度</dt>
              <dd>{j.heat ?? '—'}</dd>
            </div>
            <div>
              <dt>信息增量</dt>
              <dd>{j.informationIncrement ?? '—'}</dd>
            </div>
          </dl>
          {j.reason ? <p>{j.reason}</p> : null}
        </section>
      ))}
      <h3>来源报道</h3>
      {detail.reports.map((rep) => {
        const repUrl = sanitizeHref(rep.url);
        const checked = (hot.selectedMaterialIds || []).includes(rep.materialId);
        return (
          <article key={rep.materialId} className="hot-report">
            <h3>
              {repUrl ? (
                <a href={repUrl} {...safeExternalProps(repUrl)}>
                  {rep.title}
                </a>
              ) : (
                rep.title
              )}
            </h3>
            <p>{rep.excerpt || '来源未提供摘要。'}</p>
            <p className="muted small">
              发布 {rep.publishedAt || '未知'} · 取得 {rep.acquiredAt || '未知'}
            </p>
            <label className="small">
              <input
                type="checkbox"
                name="materialIds"
                data-hot-material={rep.materialId}
                value={rep.materialId}
                checked={checked}
                onChange={(e) =>
                  props.onHotSelectMaterial?.(rep.materialId, e.currentTarget.checked)
                }
              />{' '}
              选择此材料用于拆分或重新归属
            </label>
          </article>
        );
      })}
      {detail.reportOffset + detail.reports.length < (detail.materialCount ?? 0) ? (
        <Button
          size="sm"
          variant="secondary"
          data-hot-action="more-reports"
          disabled={Boolean(props.loading)}
          onClick={() => props.onHotAction?.('more-reports')}
        >
          更多来源报道
        </Button>
      ) : null}
      <form
        data-hot-form="brief"
        data-hot-brief="true"
        onSubmit={(e) => {
          e.preventDefault();
          props.onHotSubmit?.('brief', { channelId: briefChannelId });
        }}
      >
        <label>
          简报频道
          <Select
            name="channelId"
            value={briefChannelId}
            onChange={(e) => setBriefChannelId(e.currentTarget.value)}
          >
            {hot.channels.map((c) => (
              <option key={c.channelId} value={c.channelId}>
                {c.name}
              </option>
            ))}
          </Select>
        </label>
        <Button type="submit" variant="primary" disabled={disabled}>
          生成此事件简报
        </Button>
      </form>
      <Button
        variant="secondary"
        data-hot-action="follow-event"
        data-hot-follow="event"
        disabled={disabled}
        onClick={() => props.onHotAction?.('follow-event', { eventId: detail.canonicalId })}
      >
        加入跟踪
      </Button>
      <details className="hot-correction">
        <summary>人工纠错</summary>
        <form
          id="hot-correction"
          data-hot-form="correction"
          onSubmit={(e) => {
            e.preventDefault();
            props.onHotSubmit?.('correction', correctionForm);
          }}
        >
          <label>
            纠错类型
            <Select
              name="type"
              value={correctionForm.type}
              onChange={(e) =>
                setCorrectionForm({ ...correctionForm, type: e.currentTarget.value })
              }
            >
              <option value="title">修改标题</option>
              <option value="merge">合并到目标事件</option>
              <option value="split">拆分已选材料为新事件</option>
              <option value="reassign">将已选材料改归目标事件</option>
              <option value="times">调整发生与生效时间</option>
              <option value="channels">重新指定频道关联</option>
            </Select>
          </label>
          {['title', 'split'].includes(correctionForm.type) ? (
            <label>
              事件标题
              <input
                name="title"
                required
                value={correctionForm.title}
                onChange={(e) =>
                  setCorrectionForm({ ...correctionForm, title: e.currentTarget.value })
                }
              />
            </label>
          ) : null}
          {['merge', 'reassign'].includes(correctionForm.type) ? (
            <>
              <label>
                目标事件 ID
                <input
                  name="target"
                  required
                  value={correctionForm.target}
                  onChange={(e) =>
                    setCorrectionForm({ ...correctionForm, target: e.currentTarget.value })
                  }
                />
              </label>
              <label>
                目标事件预期版本
                <input
                  name="targetExpected"
                  type="number"
                  min="1"
                  required
                  value={correctionForm.targetExpected}
                  onChange={(e) =>
                    setCorrectionForm({
                      ...correctionForm,
                      targetExpected: e.currentTarget.value,
                    })
                  }
                />
              </label>
            </>
          ) : null}
          {correctionForm.type === 'times' ? (
            <label>
              时间 JSON（occurred 与 effective）
              <input
                name="dates"
                required
                value={correctionForm.dates}
                onChange={(e) =>
                  setCorrectionForm({ ...correctionForm, dates: e.currentTarget.value })
                }
              />
            </label>
          ) : null}
          {correctionForm.type === 'channels' ? (
            <label>
              目标频道（多选）
              <select
                name="channelIds"
                multiple
                value={correctionForm.channelIds}
                onChange={(e) =>
                  setCorrectionForm({
                    ...correctionForm,
                    channelIds: Array.from(e.currentTarget.selectedOptions).map((o) => o.value),
                  })
                }
              >
                {hot.channels.map((ch) => (
                  <option key={ch.channelId} value={ch.channelId}>
                    {ch.name}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
          <label>
            纠错原因
            <textarea
              name="reason"
              required
              rows={2}
              value={correctionForm.reason}
              onChange={(e) =>
                setCorrectionForm({ ...correctionForm, reason: e.currentTarget.value })
              }
            />
          </label>
          <Button type="submit" variant="secondary" disabled={disabled}>
            保存纠错
          </Button>
        </form>
      </details>
    </aside>
  );

  const hotInitialLoading = Boolean(hot.insightsLoading || props.loading) && !allClusters.length;
  const hotChannelCountMap = useMemo(() => {
    const map = new Map<string, number>();
    for (const ch of insights?.channels || []) {
      map.set(ch.id, ch.count);
    }
    return map;
  }, [insights?.channels]);
  const hotMacroChannels = NEWS_MACRO_SECTORS.filter(
    (sec) => (hotChannelCountMap.get(sec) || 0) > 0,
  );
  const hotIndustryChannels = NEWS_INDUSTRY_SECTORS.filter(
    (sec) => (hotChannelCountMap.get(sec) || 0) > 0,
  );
  const hotOtherCount = hotChannelCountMap.get('其他') || 0;

  return (
    <section
      className={engineMode || hot.view !== 'events' ? 'hot-reader rwb-hot-page' : 'rwb-hot-page'}
      data-hot-workspace="true"
      aria-busy={Boolean(props.loading || hot.insightsLoading)}
    >
      {engineMode || hot.view !== 'events' ? (
        <div className="rwb-sticky-page-head">
          <header className="page-header">
            <div>
              <h1>本地热点与事件引擎</h1>
              <p className="muted">共享事实与原文，按研究方向判断重要性。</p>
            </div>
            <div className="rwb-hot-header-actions">
              <Button
                variant="secondary"
                size="sm"
                data-hot-action="refresh-insights"
                disabled={Boolean(hot.insightsLoading || props.loading)}
                onClick={() =>
                  props.onHotAction ? props.onHotAction('refresh') : props.onRefresh?.()
                }
              >
                <ShellIcon name="restore" />
                刷新
              </Button>
              <Button variant="primary" size="sm" onClick={() => setEngineMode(false)}>
                返回热点洞察
              </Button>
            </div>
          </header>
        </div>
      ) : null}

      <IntelNavStrip tabs={props.navTabs} />

      {!engineMode && hot.view === 'events' ? (
        <div className="rwb-hot-insights-root" data-hot-insights="true">
          {hot.insightsError ? <StatusBanner tone="warning">{hot.insightsError}</StatusBanner> : null}

          <div className="rwb-wl-subnav" role="group" aria-label="热点研究所分类">
            <div className="rwb-wl-subnav-links rwb-wl-subnav-scroll">
              <button
                type="button"
                className={`rwb-wl-subnav-tab${activeChannel === '全市场' ? ' is-active' : ''}`}
                aria-pressed={activeChannel === '全市场'}
                onClick={() => {
                  setActiveChannel('全市场');
                  setSelectedClusterId(null);
                }}
              >
                全部
                {!hotInitialLoading ? (
                  <span className="rwb-wl-subnav-cnt">{allClusters.length}</span>
                ) : null}
              </button>
              <button
                type="button"
                className={`rwb-wl-subnav-tab${activeChannel === '自选' ? ' is-active' : ''}`}
                aria-pressed={activeChannel === '自选'}
                onClick={() => {
                  setActiveChannel('自选');
                  setSelectedClusterId(null);
                }}
              >
                自选 / 追踪
                {!hotInitialLoading && watchlistClusterCount > 0 ? (
                  <span className="rwb-wl-subnav-cnt">{watchlistClusterCount}</span>
                ) : null}
              </button>

              {hotMacroChannels.length > 0 ? (
                <span className="rwb-news-sector-sep" aria-hidden="true" />
              ) : null}
              {hotMacroChannels.map((sec) => (
                <button
                  key={sec}
                  type="button"
                  title={sec}
                  aria-label={sec}
                  className={`rwb-wl-subnav-tab${activeChannel === sec ? ' is-active' : ''}`}
                  aria-pressed={activeChannel === sec}
                  onClick={() => {
                    setActiveChannel(sec);
                    setSelectedClusterId(null);
                  }}
                >
                  {shortSectorLabel(sec)}
                  <span className="rwb-wl-subnav-cnt">{hotChannelCountMap.get(sec) || 0}</span>
                </button>
              ))}

              {hotIndustryChannels.length > 0 ? (
                <span className="rwb-news-sector-sep" aria-hidden="true" />
              ) : null}
              {hotIndustryChannels.map((sec) => (
                <button
                  key={sec}
                  type="button"
                  title={sec}
                  aria-label={sec}
                  className={`rwb-wl-subnav-tab${activeChannel === sec ? ' is-active' : ''}`}
                  aria-pressed={activeChannel === sec}
                  onClick={() => {
                    setActiveChannel(sec);
                    setSelectedClusterId(null);
                  }}
                >
                  {shortSectorLabel(sec)}
                  <span className="rwb-wl-subnav-cnt">{hotChannelCountMap.get(sec) || 0}</span>
                </button>
              ))}

              {hotOtherCount > 0 ? (
                <button
                  type="button"
                  className={`rwb-wl-subnav-tab${activeChannel === '其他' ? ' is-active' : ''}`}
                  aria-pressed={activeChannel === '其他'}
                  onClick={() => {
                    setActiveChannel('其他');
                    setSelectedClusterId(null);
                  }}
                >
                  其他
                  <span className="rwb-wl-subnav-cnt">{hotOtherCount}</span>
                </button>
              ) : null}

              {hotInitialLoading ? (
                <>
                  <span className="rwb-news-sector-sep" aria-hidden="true" />
                  <span className="rwb-skel rwb-skel-tab" aria-hidden="true" />
                  <span className="rwb-skel rwb-skel-tab is-wide" aria-hidden="true" />
                  <span className="rwb-skel rwb-skel-tab" aria-hidden="true" />
                  <span className="rwb-skel rwb-skel-tab is-wide" aria-hidden="true" />
                </>
              ) : null}
            </div>
            <div className="rwb-wl-subnav-right">
              <IntelSearchBox
                scope="hot"
                value={clusterQuery}
                ariaLabel="筛选热点主线"
                placeholder="搜索主线 / 产业链 / 标的…"
                onChange={(next) => setClusterQuery(next)}
              />
              <RefreshButton
                iconOnly
                size="md"
                loading={Boolean(hot.insightsLoading || props.loading)}
                data-hot-action="refresh-insights"
                aria-label={hot.insightsLoading ? '正在刷新热点洞察' : '刷新热点洞察'}
                title="刷新热点洞察"
                onClick={() =>
                  props.onHotAction ? props.onHotAction('refresh-insights') : props.onRefresh?.()
                }
              />
              {hot.statusState === 'ready' ? (
                <button
                  type="button"
                  className="rwb-wl-text-toggle rwb-hot-engine-more"
                  title="本地热点引擎管理（高级）"
                  aria-label="本地热点引擎管理"
                  onClick={() => setEngineMode(true)}
                >
                  ⋯
                </button>
              ) : null}
            </div>
          </div>

          {!selectedCluster ? (
            <div className="rwb-hot-split-layout">
              <section className="rwb-hot-main" aria-label="热点主线排行">
                {!hotInitialLoading && channelFilteredClusters.length > 0 ? (
                  <div className="rwb-hot-command-bar">
                    <div className="rwb-hot-stage-tabs" role="group" aria-label="交易阶段快筛">
                      {[
                        { id: 'all', label: '全部阶段', count: channelFilteredClusters.length, tone: 'neutral' },
                        { id: 'catalyst_start', label: '催化启动', count: stageCounts.catalyst_start, tone: 'emerald' },
                        { id: 'main_trend', label: '主升趋势', count: stageCounts.main_trend, tone: 'blue' },
                        { id: 'high_divergence', label: '高位分歧', count: stageCounts.high_divergence, tone: 'amber' },
                        { id: 'cooling', label: '回调观察', count: stageCounts.cooling, tone: 'slate' },
                      ]
                        .filter((item) => item.id === 'all' || item.count > 0)
                        .map((item) => (
                          <button
                            key={item.id}
                            type="button"
                            className={`rwb-hot-stage-tab is-${item.tone}${activeStageFilter === item.id ? ' is-active' : ''}`}
                            aria-pressed={activeStageFilter === item.id}
                            onClick={() => setActiveStageFilter(item.id)}
                          >
                            {item.id !== 'all' ? (
                              <span className={`rwb-hot-stage-dot is-${item.tone}`} aria-hidden="true" />
                            ) : null}
                            <span>{item.label}</span>
                            <b>{item.count}</b>
                          </button>
                        ))}
                    </div>

                    <div className="rwb-hot-command-right">
                      <div className="rwb-intel-mode-switch" role="group" aria-label="买方排序切片">
                        {(
                          [
                            { id: 'heat', label: '热度' },
                            { id: 'catalyst', label: '甜点优先' },
                            { id: 'excess', label: '5日超额' },
                            { id: 'pulse', label: '24h异动' },
                          ] as const
                        ).map((opt) => (
                          <button
                            key={opt.id}
                            type="button"
                            className={`rwb-intel-mode-btn${sortMode === opt.id ? ' is-active' : ''}`}
                            aria-pressed={sortMode === opt.id}
                            onClick={() => setSortMode(opt.id)}
                          >
                            {opt.label}
                          </button>
                        ))}
                      </div>

                      <div className="rwb-intel-mode-switch" role="group" aria-label="视图切换">
                        <button
                          type="button"
                          className={`rwb-intel-mode-btn${viewMode === 'cards' ? ' is-active' : ''}`}
                          aria-pressed={viewMode === 'cards'}
                          onClick={() => setViewMode('cards')}
                        >
                          列表
                        </button>
                        <button
                          type="button"
                          className={`rwb-intel-mode-btn${viewMode === 'table' ? ' is-active' : ''}`}
                          aria-pressed={viewMode === 'table'}
                          onClick={() => setViewMode('table')}
                        >
                          数据表
                        </button>
                      </div>

                      {!radarOpen && channelFilteredClusters.length >= 2 ? (
                        <button
                          type="button"
                          className="rwb-hot-radar-toggle"
                          onClick={() => setRadarOpen(true)}
                        >
                          全景图
                        </button>
                      ) : null}

                      <button
                        type="button"
                        className="rwb-hot-morning-btn"
                        title="打包今日主线全景、甜点区与全球研读到 Harness 生成晨会简报"
                        onClick={triggerMorningBriefHarness}
                      >
                        今日晨报
                      </button>
                    </div>
                  </div>
                ) : null}

                {compareClusters.length > 0 ? (
                  <div className="rwb-hot-compare-bar" role="region" aria-label="主线横向对比栏">
                    <div className="rwb-hot-compare-chips">
                      <span className="rwb-hot-compare-label">对比栏 ({compareClusters.length}/3)</span>
                      {compareClusters.map((cc) => (
                        <span key={cc.id} className="rwb-hot-compare-chip">
                          {cc.name}
                          <button
                            type="button"
                            aria-label={`移除 ${cc.name}`}
                            onClick={() => toggleCompareCluster(cc.id)}
                          >
                            ×
                          </button>
                        </span>
                      ))}
                    </div>
                    <div className="rwb-hot-compare-actions">
                      <button
                        type="button"
                        className="rwb-hot-compare-go"
                        disabled={compareClusters.length < 2}
                        onClick={() => setCompareDrawerOpen(true)}
                      >
                        {compareClusters.length < 2 ? '再选 1 条对比' : '赔率对比'}
                      </button>
                      <button
                        type="button"
                        className="rwb-hot-inline-act"
                        onClick={() => {
                          setCompareIds([]);
                          setCompareDrawerOpen(false);
                        }}
                      >
                        清空
                      </button>
                    </div>
                  </div>
                ) : null}

                {!hotInitialLoading && radarOpen && channelFilteredClusters.length >= 2 ? (
                  <HotOverviewVisual
                    clusters={channelFilteredClusters}
                    activeStageFilter={activeStageFilter}
                    chartMode={chartMode}
                    onChartModeChange={setChartMode}
                    metric={radarMetric}
                    onMetricChange={setRadarMetric}
                    onSelectCluster={(cluster) => {
                      setSelectedClusterId(cluster.id);
                      setRefKindFilter('全部');
                      setDetailRightTab('events');
                    }}
                    onCollapse={() => setRadarOpen(false)}
                  />
                ) : null}

                {hotInitialLoading ? (
                  <div className="rwb-news-skeleton-list" role="status" aria-label="正在加载全市场热点主线">
                    {[0, 1, 2, 3, 4, 5].map((idx) => (
                      <div key={idx} className="rwb-news-skeleton-card" aria-hidden="true">
                        <div className="rwb-news-skeleton-meta">
                          <span className="rwb-skel rwb-skel-num" />
                          <span className="rwb-skel rwb-skel-badge" />
                          <span className="rwb-skel rwb-skel-badge is-short" />
                        </div>
                        <div className={`rwb-skel rwb-skel-title is-w${(idx % 3) + 1}`} />
                        <div className="rwb-skel rwb-skel-line" />
                        <div className="rwb-skel rwb-skel-line is-short" />
                      </div>
                    ))}
                  </div>
                ) : !filteredClusters.length ? (
                  <div className="d-empty" role="status">
                    <h2>当前频道暂无匹配热点</h2>
                    <p>可切换回「全市场」或清空搜索关键词查看全部主线热点。</p>
                    {activeChannel !== '全市场' || clusterQuery || activeStageFilter !== 'all' ? (
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => {
                          setActiveChannel('全市场');
                          setActiveStageFilter('all');
                          setClusterQuery('');
                        }}
                      >
                        查看全市场热点
                      </Button>
                    ) : null}
                  </div>
                ) : viewMode === 'table' ? (
                  <div className="rwb-hot-matrix-table-wrap">
                    <table className="rwb-hot-matrix-table">
                      <thead>
                        <tr>
                          <th>#</th>
                          <th>主线 / 核心催化</th>
                          <th>阶段</th>
                          <th className="is-num">5日</th>
                          <th className="is-num">1日</th>
                          <th className="is-num">20日</th>
                          <th className="is-num">5日超额</th>
                          <th>行业拥挤度</th>
                          <th>核心标的</th>
                          <th className="is-num">脉冲</th>
                          <th aria-label="操作" />
                        </tr>
                      </thead>
                      <tbody>
                        {filteredClusters.map((c, idx) => {
                          const ret5 = formatPctChip(c.market?.return5d);
                          const ret1 = formatPctChip(c.market?.return1d);
                          const ret20 = formatPctChip(c.market?.return20d);
                          const ex5 = formatPctChip(c.market?.excess5d);
                          const stage = c.tradingStage;
                          const cleanSubtitle = stripHotTitlePrefix(c.name, c.title);
                          const showSubtitle = cleanSubtitle && cleanSubtitle !== c.name;
                          const tracked = Boolean(trackedMap[c.id]);
                          const crowdPct = stage?.crowdingPct;
                          const crowdTone =
                            crowdPct == null
                              ? 'neutral'
                              : crowdPct >= 75
                                ? 'high'
                                : crowdPct >= 40
                                  ? 'mid'
                                  : 'low';
                          return (
                            <tr
                              key={c.id}
                              className={`rwb-hot-matrix-tr${stage ? ` is-stage-${stage.tone}` : ''}`}
                              onClick={() => {
                                setSelectedClusterId(c.id);
                                setRefKindFilter('全部');
                                setDetailRightTab('events');
                              }}
                            >
                              <td className="rwb-hot-td-rank">
                                <span className={idx < 3 ? 'is-top3' : undefined}>{c.rank}</span>
                              </td>
                              <td className="rwb-hot-td-theme">
                                <strong>{c.name}</strong>
                                {showSubtitle ? <span>{cleanSubtitle}</span> : null}
                              </td>
                              <td>
                                {stage ? (
                                  <span className={`rwb-hot-stage-pill is-${stage.tone}`}>
                                    {stage.label}
                                  </span>
                                ) : (
                                  '—'
                                )}
                              </td>
                              <td className={`is-num is-strong${ret5 ? ` is-${ret5.tone}` : ''}`}>
                                {ret5?.text || '—'}
                              </td>
                              <td className={`is-num${ret1 ? ` is-${ret1.tone}` : ''}`}>
                                {ret1?.text || '—'}
                              </td>
                              <td className={`is-num${ret20 ? ` is-${ret20.tone}` : ''}`}>
                                {ret20?.text || '—'}
                              </td>
                              <td className={`is-num${ex5 ? ` is-${ex5.tone}` : ''}`}>
                                {ex5?.text || '—'}
                              </td>
                              <td className="rwb-hot-td-crowd">
                                {stage?.industryName ? (
                                  <div className="rwb-hot-crowd-mini">
                                    <span>
                                      {stage.industryName}{' '}
                                      {crowdPct != null ? `${Math.round(crowdPct)}%` : ''}
                                    </span>
                                    {crowdPct != null ? (
                                      <i className={`rwb-hot-crowd-bar is-${crowdTone}`}>
                                        <b style={{ width: `${Math.max(8, Math.min(100, crowdPct))}%` }} />
                                      </i>
                                    ) : null}
                                  </div>
                                ) : (
                                  '—'
                                )}
                              </td>
                              <td className="rwb-hot-td-stocks" onClick={(e) => e.stopPropagation()}>
                                {c.beneficiaries.slice(0, 2).map((b) => (
                                  <a
                                    key={b.symbol}
                                    className="rwb-hot-td-stock-link"
                                    href={buildDiscoveryAssetHref(
                                      b.symbol,
                                      b.market === 'INDEX' ? 'index' : 'stock',
                                      'overview',
                                    )}
                                  >
                                    {b.name}
                                  </a>
                                ))}
                              </td>
                              <td className="is-num">
                                {(c.recentFlashCount || 0) > 0 ? (
                                  <span className="rwb-hot-flash-count">+{c.recentFlashCount}</span>
                                ) : (
                                  <span className="muted">{c.docCount}</span>
                                )}
                              </td>
                              <td className="rwb-hot-td-act" onClick={(e) => e.stopPropagation()}>
                                <button
                                  type="button"
                                  className={`rwb-hot-inline-act${compareIds.includes(c.id) ? ' is-compared' : ''}`}
                                  title="加入主线横向对比（最多3条）"
                                  onClick={() => toggleCompareCluster(c.id)}
                                >
                                  {compareIds.includes(c.id) ? '✓对比' : '+对比'}
                                </button>
                                <button
                                  type="button"
                                  className={`rwb-hot-icon-btn${tracked ? ' is-tracked' : ''}`}
                                  disabled={trackingBusyId === c.id}
                                  title={tracked ? '取消追踪主线' : '加入主线追踪'}
                                  onClick={() => toggleTrackCluster(c)}
                                >
                                  {tracked ? '★' : '☆'}
                                </button>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <div className="rwb-hot-cluster-list">
                    {filteredClusters.map((c, idx) => {
                      const ret5 = formatPctChip(c.market?.return5d);
                      const ret1 = formatPctChip(c.market?.return1d);
                      const ret20 = formatPctChip(c.market?.return20d);
                      const ex5 = formatPctChip(c.market?.excess5d);
                      const cleanSubtitle = stripHotTitlePrefix(c.name, c.title);
                      const showSubtitle = Boolean(cleanSubtitle && cleanSubtitle !== c.name);
                      const stage = c.tradingStage;
                      const tracked = trackedMap[c.id];
                      const exactWl = watchlistExactMatch(c);
                      const heatPct = Math.max(20, Math.min(100, c.heatScore));
                      const crowdPct = stage?.crowdingPct;
                      const crowdTone =
                        crowdPct == null
                          ? 'neutral'
                          : crowdPct >= 75
                            ? 'high'
                            : crowdPct >= 40
                              ? 'mid'
                              : 'low';
                      const flashExpanded = expandedFlashId === c.id;
                      return (
                        <article
                          key={c.id}
                          className={`rwb-hot-cluster-row is-matrix${stage ? ` is-stage-${stage.tone}` : ''}${idx < 3 ? ' is-top-tier' : ''}`}
                          onClick={() => {
                            setSelectedClusterId(c.id);
                            setRefKindFilter('全部');
                            setDetailRightTab('events');
                          }}
                        >
                          <div className="rwb-hot-rank-col">
                            <span className={`rwb-hot-rank-num${idx < 3 ? ' is-top3' : ''}`}>
                              {c.rank}
                            </span>
                            <span className="rwb-hot-heat-tag">{c.heatScore}</span>
                            <span className="rwb-hot-heat-bar" aria-hidden="true">
                              <i style={{ width: `${heatPct}%` }} />
                            </span>
                          </div>

                          <div className="rwb-hot-cluster-body">
                            <div className="rwb-hot-card-headline-row">
                              <h3 className="rwb-hot-card-primary-name">{c.name}</h3>
                              {showSubtitle ? (
                                <span className="rwb-hot-card-catalyst">· {cleanSubtitle}</span>
                              ) : null}
                              <div className="rwb-hot-card-badges">
                                {stage ? (
                                  <span
                                    className={`rwb-hot-stage-pill is-${stage.tone}`}
                                    title={stage.reason || stage.label}
                                  >
                                    {stage.label}
                                  </span>
                                ) : null}
                                {tracked ? (
                                  <span className="rwb-hot-tracked-pill">
                                    已追踪
                                    {(tracked.delta_doc_count || 0) > 0
                                      ? ` +${tracked.delta_doc_count}`
                                      : ''}
                                  </span>
                                ) : exactWl ? (
                                  <span className="rwb-hot-watch-exact-pill">自选</span>
                                ) : null}
                              </div>
                            </div>

                            {c.thesis ? <p className="rwb-hot-cluster-thesis">{c.thesis}</p> : null}

                            {c.chainSteps.length >= 2 ? (
                              <div className="rwb-hot-inline-chain" aria-label="产业链传导">
                                {c.chainSteps.slice(0, 3).map((step, sIdx) => (
                                  <React.Fragment key={sIdx}>
                                    {sIdx > 0 ? <span className="rwb-hot-chain-arrow">→</span> : null}
                                    <span className="rwb-hot-chain-node">{step}</span>
                                  </React.Fragment>
                                ))}
                              </div>
                            ) : null}

                            <div className="rwb-hot-cluster-foot">
                              <div
                                className="rwb-news-stock-row"
                                onClick={(e) => e.stopPropagation()}
                              >
                                {c.beneficiaries.slice(0, 4).map((b) => {
                                  const chipPct = formatPctChip(b.pct1d ?? b.pct5d);
                                  return (
                                    <a
                                      key={b.symbol}
                                      className="rwb-hot-stock-chip"
                                      href={buildDiscoveryAssetHref(
                                        b.symbol,
                                        b.market === 'INDEX' ? 'index' : 'stock',
                                        'overview',
                                      )}
                                    >
                                      <span>{b.name}</span>
                                      {chipPct ? (
                                        <b className={`is-${chipPct.tone}`}>{chipPct.text}</b>
                                      ) : null}
                                    </a>
                                  );
                                })}
                              </div>
                              <div
                                className="rwb-hot-card-actions"
                                onClick={(e) => e.stopPropagation()}
                              >
                                {(c.recentFlashCount || 0) > 0 ? (
                                  <button
                                    type="button"
                                    className={`rwb-hot-flash-btn${flashExpanded ? ' is-open' : ''}`}
                                    aria-expanded={flashExpanded}
                                    onClick={() =>
                                      setExpandedFlashId((prev) => (prev === c.id ? null : c.id))
                                    }
                                  >
                                    24h +{c.recentFlashCount} 快讯
                                  </button>
                                ) : null}
                                <button
                                  type="button"
                                  className={`rwb-hot-inline-act${compareIds.includes(c.id) ? ' is-compared' : ''}`}
                                  title="加入主线横向对比（最多 3 条）"
                                  onClick={() => toggleCompareCluster(c.id)}
                                >
                                  {compareIds.includes(c.id) ? '✓ 对比中' : '+ 对比'}
                                </button>
                                <button
                                  type="button"
                                  className={`rwb-hot-inline-act${tracked ? ' is-tracked' : ''}`}
                                  disabled={trackingBusyId === c.id}
                                  title={tracked ? '取消追踪主线' : '加入主线追踪'}
                                  onClick={() => toggleTrackCluster(c)}
                                >
                                  {tracked ? '★ 已追踪' : '☆ 追踪'}
                                </button>
                                <Button
                                  variant="ghost"
                                  size="sm"
                                  data-logic-intake-handoff={c.id}
                                  onClick={() =>
                                    handoffToLogicIntake({
                                      title: c.title || c.name,
                                      text:
                                        [
                                          c.thesis,
                                          c.recentChange,
                                          c.chainSteps.length ? `产业链：${c.chainSteps.join(' → ')}` : '',
                                          ...c.divergences
                                            .slice(0, 3)
                                            .map((d) => `${d.thesis}${d.verify ? `（验证：${d.verify}）` : ''}`),
                                        ]
                                          .map((p) => String(p || '').trim())
                                          .filter(Boolean)
                                          .join('\n\n') || c.name,
                                      source_label: '热点洞察主线',
                                      evidence_tier: 'L2',
                                      doc_date: c.market?.asOf,
                                      target_symbol: c.beneficiaries[0]?.symbol,
                                    })
                                  }
                                >
                                  <ShellIcon name="layers" />
                                  <span>送入逻辑拆解</span>
                                </Button>
                                <button
                                  type="button"
                                  className="rwb-hot-inline-act is-accent"
                                  title="带入 Harness 深度推演"
                                  onClick={() => triggerHotHarness(c)}
                                >
                                  推演
                                </button>
                              </div>
                            </div>

                            {flashExpanded && c.recentFlashes?.length ? (
                              <div
                                className="rwb-hot-inline-flash-panel"
                                onClick={(e) => e.stopPropagation()}
                              >
                                {c.recentFlashes.slice(0, 3).map((fl) => (
                                  <div key={fl.id} className="rwb-hot-inline-flash-item">
                                    <span className="rwb-hot-inline-flash-src">
                                      {fl.source || '快讯'}
                                    </span>
                                    <strong className="rwb-hot-inline-flash-title">{fl.title}</strong>
                                    {fl.publishedAt ? (
                                      <time>{fl.publishedAt.slice(11, 16) || fl.publishedAt}</time>
                                    ) : null}
                                  </div>
                                ))}
                              </div>
                            ) : null}
                          </div>

                          <div className="rwb-hot-telemetry-col" aria-label="行情与拥挤度指标">
                            <div className="rwb-hot-tele-hero">
                              <div className="rwb-hot-tele-hero-left">
                                <span className="rwb-hot-tele-k">5日</span>
                                <HotMicroSparkline
                                  points={c.market?.trendPoints}
                                  tone={ret5?.tone || ret20?.tone}
                                />
                              </div>
                              <strong className={`rwb-hot-tele-v${ret5 ? ` is-${ret5.tone}` : ''}`}>
                                {ret5?.text || '—'}
                              </strong>
                            </div>
                            <div className="rwb-hot-tele-subgrid">
                              <div>
                                <span>1日</span>
                                <b className={ret1 ? `is-${ret1.tone}` : undefined}>
                                  {ret1?.text || '—'}
                                </b>
                              </div>
                              <div>
                                <span>超额</span>
                                <b className={ex5 ? `is-${ex5.tone}` : undefined}>
                                  {ex5?.text || '—'}
                                </b>
                              </div>
                              <div>
                                <span>20日</span>
                                <b className={ret20 ? `is-${ret20.tone}` : undefined}>
                                  {ret20?.text || '—'}
                                </b>
                              </div>
                            </div>
                            {stage?.industryName ? (
                              <div
                                className="rwb-hot-tele-crowd"
                                title={`中信行业拥挤度：${stage.industryName} ${crowdPct != null ? `${Math.round(crowdPct)}%` : ''} (${stage.crowdingLabel || ''}${stage.crowdingDirection ? ` · ${stage.crowdingDirection}` : ''})`}
                              >
                                <div className="rwb-hot-tele-crowd-head">
                                  <span>
                                    {stage.industryName}
                                    {stage.crowdingDirection ? (
                                      <em className="rwb-hot-crowd-dir"> · {stage.crowdingDirection}</em>
                                    ) : null}
                                  </span>
                                  <b>
                                    {crowdPct != null ? `${Math.round(crowdPct)}%` : stage.crowdingLabel}
                                  </b>
                                </div>
                                {crowdPct != null ? (
                                  <span className={`rwb-hot-crowd-bar is-${crowdTone}`}>
                                    <b style={{ width: `${Math.max(8, Math.min(100, crowdPct))}%` }} />
                                  </span>
                                ) : null}
                              </div>
                            ) : null}
                            <div className="rwb-hot-tele-foot">
                              <span>
                                {c.docCount} 事件 · {c.divergences.length} 分歧
                              </span>
                              <span className="rwb-hot-tele-arrow">›</span>
                            </div>
                          </div>
                        </article>
                      );
                    })}
                  </div>
                )}
              </section>

              <aside className="rwb-hot-sidebar" aria-label="精选研读与科技情报">
                {hotInitialLoading ? (
                  <section className="rwb-news-side-card">
                    <h2 className="rwb-news-side-title">全球研读与科技榜</h2>
                    <div className="rwb-news-skeleton-side" aria-hidden="true">
                      {[0, 1, 2, 3].map((idx) => (
                        <div key={idx} className="rwb-news-skeleton-rank">
                          <span className={`rwb-skel rwb-skel-rank-bar is-w${(idx % 3) + 1}`} />
                        </div>
                      ))}
                    </div>
                  </section>
                ) : activeBriefings.length ? (
                  <section className="rwb-hot-side-deck">
                    <div className="rwb-hot-side-tabs" role="tablist" aria-label="右侧情报名单">
                      {activeBriefings.map((b) => {
                        const shortTitle =
                          b.id === 'daily_reading'
                            ? '全球研读'
                            : b.id === 'aihot'
                              ? 'AI 科技榜'
                              : '反证催化';
                        const isActive = resolvedSidebarBriefing?.id === b.id;
                        return (
                          <button
                            key={b.id}
                            type="button"
                            role="tab"
                            aria-selected={isActive}
                            className={`rwb-hot-side-tab${isActive ? ' is-active' : ''}`}
                            onClick={() => setSidebarTab(b.id)}
                          >
                            <span>{shortTitle}</span>
                            <b>{b.items?.length || 0}</b>
                          </button>
                        );
                      })}
                    </div>

                    {resolvedSidebarBriefing ? (
                      <div className="rwb-hot-side-pane">
                        {resolvedSidebarBriefing.id === 'aihot' &&
                        resolvedSidebarBriefing.mode === 'remote_mcp' ? (
                          <div className="rwb-hot-side-header">
                            <div className="rwb-hot-side-title-group">
                              <span className="rwb-hot-side-badge">
                                aihot.news · {resolvedSidebarBriefing.badge || '实时'}
                              </span>
                            </div>
                            <button
                              type="button"
                              className="rwb-hot-side-link"
                              onClick={() => openAihotDigest('daily')}
                            >
                              日报/周报 ›
                            </button>
                          </div>
                        ) : null}

                        <div className="rwb-hot-side-list">
                          {(resolvedSidebarBriefing.items || []).slice(0, 10).map((it, idx) => {
                            const isRemoteAihot =
                              resolvedSidebarBriefing.id === 'aihot' &&
                              resolvedSidebarBriefing.mode === 'remote_mcp';
                            const isDaily = resolvedSidebarBriefing.id === 'daily_reading';
                            return (
                              <div
                                key={it.eventId || idx}
                                className={`rwb-hot-side-item${isRemoteAihot && it.storyId ? ' is-clickable' : ''}`}
                                onClick={() => {
                                  if (isRemoteAihot && it.storyId) {
                                    openAihotStory(it.storyId);
                                  }
                                }}
                              >
                                <div className="rwb-hot-side-item-head">
                                  {typeof it.rank === 'number' ? (
                                    <span
                                      className={`rwb-hot-side-rank${it.rank <= 3 ? ' is-top3' : ''}`}
                                    >
                                      {String(it.rank).padStart(2, '0')}
                                    </span>
                                  ) : (
                                    <span className="rwb-hot-side-index">
                                      {String(idx + 1).padStart(2, '0')}
                                    </span>
                                  )}
                                  <strong className="rwb-hot-side-item-title">{it.title}</strong>
                                </div>

                                {isRemoteAihot ? (
                                  <div className="rwb-hot-side-aihot-meta">
                                    {it.quote ? <span>{it.quote}</span> : null}
                                    <span className="rwb-hot-side-open-hint">时间线</span>
                                  </div>
                                ) : (
                                  <>
                                    {it.reason ? (
                                      <p className="rwb-hot-side-reason">{it.reason}</p>
                                    ) : null}
                                    <div className="rwb-hot-side-item-foot">
                                      <div className="rwb-hot-side-foot-left" onClick={(e) => e.stopPropagation()}>
                                        {it.matchedThemes?.length ? (
                                          it.matchedThemes.map((mt) => {
                                            const mtRet = formatPctChip(mt.return5d);
                                            return (
                                              <button
                                                key={mt.id}
                                                type="button"
                                                className="rwb-hot-side-theme-pill"
                                                title={`打开关联主线「${mt.name}」`}
                                                onClick={() => {
                                                  setSelectedClusterId(mt.id);
                                                  setRefKindFilter('全部');
                                                  setDetailRightTab('events');
                                                }}
                                              >
                                                <span>{mt.name}</span>
                                                {mtRet ? (
                                                  <b className={`is-${mtRet.tone}`}>{mtRet.text}</b>
                                                ) : null}
                                              </button>
                                            );
                                          })
                                        ) : (
                                          <>
                                            {it.kind ? (
                                              <span className="rwb-hot-side-source-tag">{it.kind}</span>
                                            ) : null}
                                            {it.quote ? (
                                              <span className="rwb-hot-side-en-orig" data-tooltip={it.quote}>
                                                {it.quote}
                                              </span>
                                            ) : null}
                                          </>
                                        )}
                                      </div>
                                      {isDaily ? (
                                        <button
                                          type="button"
                                          className="rwb-hot-side-ask"
                                          onClick={(e) => {
                                            e.stopPropagation();
                                            triggerQuickHarnessPrompt(
                                              it.title,
                                              `${it.reason || ''} ${it.quote || ''}`.trim(),
                                              '宏观与地缘',
                                            );
                                          }}
                                        >
                                          推演
                                        </button>
                                      ) : null}
                                    </div>
                                  </>
                                )}
                              </div>
                            );
                          })}
                        </div>
                      </div>
                    ) : null}
                  </section>
                ) : null}
              </aside>
            </div>
          ) : (
            <div className="rwb-hot-detail-view" data-hot-detail-3col="true">
              <div className="rwb-hot-detail-topbar">
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => setSelectedClusterId(null)}
                >
                  ← 返回热点列表
                </Button>
                <div className="rwb-hot-detail-actions">
                  <a
                    className="rwb-button"
                    data-variant="secondary"
                    data-size="sm"
                    href={`#/intel/search?kind=research&q=${encodeURIComponent(selectedCluster.name)}`}
                  >
                    查相关研报
                  </a>
                  <a
                    className="rwb-button"
                    data-variant="secondary"
                    data-size="sm"
                    href="#/intel/timeline"
                  >
                    财经日历
                  </a>
                  <Button
                    variant={trackedMap[selectedCluster.id] ? 'secondary' : 'secondary'}
                    size="sm"
                    disabled={trackingBusyId === selectedCluster.id}
                    onClick={() => toggleTrackCluster(selectedCluster)}
                  >
                    {trackedMap[selectedCluster.id] ? '✓ 已追踪主线' : '+ 追踪主线'}
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    data-logic-intake-handoff={selectedCluster.id}
                    onClick={() =>
                      handoffToLogicIntake({
                        title: selectedCluster.title || selectedCluster.name,
                        text:
                          [
                            selectedCluster.thesis,
                            selectedCluster.recentChange,
                            selectedCluster.chainSteps.length
                              ? `产业链：${selectedCluster.chainSteps.join(' → ')}`
                              : '',
                            ...selectedCluster.divergences
                              .slice(0, 4)
                              .map((d) => `${d.thesis}${d.verify ? `（验证：${d.verify}）` : ''}`),
                          ]
                            .map((p) => String(p || '').trim())
                            .filter(Boolean)
                            .join('\n\n') || selectedCluster.name,
                        source_label: '热点洞察详情',
                        evidence_tier: 'L2',
                        doc_date: selectedCluster.market?.asOf,
                        target_symbol: selectedCluster.beneficiaries[0]?.symbol,
                      })
                    }
                  >
                    <ShellIcon name="layers" />
                    <span>送入逻辑拆解</span>
                  </Button>
                  <Button
                    variant="primary"
                    size="sm"
                    onClick={() => triggerHotHarness(selectedCluster)}
                  >
                    带入 Harness 深度推演
                  </Button>
                </div>
              </div>

              <div className="rwb-hot-detail-grid">
                <aside className="rwb-hot-switcher" aria-label="今日热点快速切换">
                  <h2 className="rwb-news-side-title">今日热点 ({allClusters.length})</h2>
                  <div className="rwb-hot-switcher-list">
                    {allClusters.map((c) => (
                      <button
                        key={c.id}
                        type="button"
                        className={`rwb-hot-switch-item${c.id === selectedCluster.id ? ' active' : ''}`}
                        onClick={() => {
                          setSelectedClusterId(c.id);
                          setRefKindFilter('全部');
                        }}
                      >
                        <span className="rwb-hot-switch-rank">{c.rank}</span>
                        <span className="rwb-hot-switch-name">{c.name}</span>
                        <span className="rwb-hot-switch-heat">{c.heatScore}</span>
                      </button>
                    ))}
                  </div>
                </aside>

                <article className="rwb-hot-detail-main">
                  <header className="rwb-hot-detail-head">
                    <div className="rwb-hot-cluster-meta">
                      <span className="rwb-hot-heat-tag">
                        #{selectedCluster.rank} · 催化热度 {selectedCluster.heatScore}
                      </span>
                      {selectedCluster.tradingStage ? (
                        <span
                          className={`rwb-hot-stage-pill is-${selectedCluster.tradingStage.tone}`}
                          title={selectedCluster.tradingStage.reason}
                        >
                          {selectedCluster.tradingStage.label}
                          {selectedCluster.tradingStage.crowdingLabel
                            ? ` · ${selectedCluster.tradingStage.crowdingLabel}`
                            : ''}
                        </span>
                      ) : null}
                      {(selectedCluster.recentFlashCount || 0) > 0 ? (
                        <span className="rwb-hot-flash-pill">
                          24h +{selectedCluster.recentFlashCount} 快讯
                        </span>
                      ) : null}
                      <span className="rwb-hot-badge">
                        证据支撑：{selectedCluster.supportLevel || '中'}
                      </span>
                      {selectedCluster.market?.asOf ? (
                        <span className="rwb-hot-sub-hint">
                          行情截至 {selectedCluster.market.asOf}
                        </span>
                      ) : null}
                    </div>
                    <div className="rwb-hot-detail-title-row">
                      <h2>{selectedCluster.name}</h2>
                      {stripHotTitlePrefix(selectedCluster.name, selectedCluster.title) !==
                      selectedCluster.name ? (
                        <span className="rwb-hot-detail-subtitle">
                          {stripHotTitlePrefix(selectedCluster.name, selectedCluster.title)}
                        </span>
                      ) : null}
                    </div>
                    {selectedCluster.tradingStage?.reason ? (
                      <p className="rwb-hot-stage-reason">
                        交易阶段研判：{selectedCluster.tradingStage.reason}
                      </p>
                    ) : null}
                  </header>

                  <div className="rwb-hot-kpi-ribbon" aria-label="行情与行业量化仪表带">
                    {(() => {
                      const d1 = formatPctChip(selectedCluster.market?.return1d);
                      const d5 = formatPctChip(selectedCluster.market?.return5d);
                      const ex5 = formatPctChip(selectedCluster.market?.excess5d);
                      const d20 = formatPctChip(selectedCluster.market?.return20d);
                      const st = selectedCluster.tradingStage;
                      const cp = st?.crowdingPct;
                      const cTone =
                        cp == null ? 'neutral' : cp >= 75 ? 'high' : cp >= 40 ? 'mid' : 'low';
                      return (
                        <>
                          <div className="rwb-hot-kpi-cell">
                            <span>1日涨跌</span>
                            <strong className={d1 ? `is-${d1.tone}` : undefined}>
                              {d1?.text || '—'}
                            </strong>
                          </div>
                          <div className="rwb-hot-kpi-cell">
                            <span>5日涨跌</span>
                            <strong className={d5 ? `is-${d5.tone}` : undefined}>
                              {d5?.text || '—'}
                            </strong>
                          </div>
                          <div className="rwb-hot-kpi-cell">
                            <span>5日相对超额</span>
                            <strong className={ex5 ? `is-${ex5.tone}` : undefined}>
                              {ex5?.text || '—'}
                            </strong>
                          </div>
                          <div className="rwb-hot-kpi-cell">
                            <span>20日涨跌</span>
                            <strong className={d20 ? `is-${d20.tone}` : undefined}>
                              {d20?.text || '—'}
                            </strong>
                          </div>
                          {st?.industryName ? (
                            <>
                              <div className="rwb-hot-kpi-cell">
                                <span>中信行业</span>
                                <strong>{st.industryName}</strong>
                              </div>
                              <div className="rwb-hot-kpi-cell">
                                <span>行业拥挤度</span>
                                <strong>
                                  {st.crowdingLabel || '—'}
                                  {cp != null ? ` · ${Math.round(cp)}%` : ''}
                                </strong>
                                {cp != null ? (
                                  <span className={`rwb-hot-crowd-bar is-${cTone}`}>
                                    <b style={{ width: `${Math.max(8, Math.min(100, cp))}%` }} />
                                  </span>
                                ) : null}
                              </div>
                              <div className="rwb-hot-kpi-cell">
                                <span>趋势信号</span>
                                <strong>{st.trendLabel || '—'}</strong>
                              </div>
                              <div className="rwb-hot-kpi-cell">
                                <span>景气 / PE</span>
                                <strong>
                                  {st.prosperityScore != null ? st.prosperityScore.toFixed(1) : '—'}
                                  {' / '}
                                  {st.pe != null ? `${st.pe.toFixed(1)}x` : '—'}
                                </strong>
                              </div>
                            </>
                          ) : null}
                        </>
                      );
                    })()}
                  </div>

                  <div className="rwb-hot-thesis-box">
                    <strong>核心买方逻辑：</strong>
                    <span>{selectedCluster.thesis}</span>
                    {selectedCluster.recentChange &&
                    selectedCluster.recentChange !== selectedCluster.thesis ? (
                      <p className="rwb-hot-recent-change">
                        <strong>最新边际变化：</strong>
                        {selectedCluster.recentChange}
                      </p>
                    ) : null}
                  </div>

                  <section className="rwb-hot-section">
                    <h3>核心受益标的与行情代理</h3>
                    {selectedCluster.beneficiaries.length ? (
                      <div className="rwb-hot-ben-grid">
                        {selectedCluster.beneficiaries.map((b) => {
                          const p1 = formatPctChip(b.pct1d);
                          const p5 = formatPctChip(b.pct5d);
                          return (
                            <div key={b.symbol} className="rwb-hot-ben-card">
                              <div className="rwb-hot-ben-top">
                                <a
                                  href={buildDiscoveryAssetHref(
                                    b.symbol,
                                    b.market === 'INDEX' ? 'index' : 'stock',
                                    'overview',
                                  )}
                                >
                                  <strong>{b.name}</strong>
                                  <span>{b.symbol}</span>
                                </a>
                                <div className="rwb-hot-ben-badges">
                                  {b.isCore ? <span className="rwb-hot-priority-pill">核心</span> : null}
                                  {p1 ? (
                                    <span className={`rwb-hot-pct is-${p1.tone}`}>{p1.text}</span>
                                  ) : p5 ? (
                                    <span className={`rwb-hot-pct is-${p5.tone}`}>5日 {p5.text}</span>
                                  ) : null}
                                </div>
                              </div>
                              <p>{b.logic || b.role || '主线关联标的'}</p>
                            </div>
                          );
                        })}
                      </div>
                    ) : (
                      <p className="d-inline-note">当前主线尚未映射个股，可带入 Harness 补齐受益标的清单。</p>
                    )}
                  </section>

                  <section className="rwb-hot-section">
                    <div className="rwb-news-side-head">
                      <h3>卖方一致预期与评级变动（知丘）</h3>
                      <button
                        type="button"
                        className="d-text-button"
                        disabled={Boolean(selectedEnrichment?.loading)}
                        onClick={() => loadThemeEnrichment(selectedCluster.id, true)}
                      >
                        {selectedEnrichment?.loading ? '同步中…' : '刷新卖方资料'}
                      </button>
                    </div>
                    {selectedEnrichment?.data?.zhiqiu_status?.state === 'quiet_hours' ? (
                      <p className="d-inline-note">
                        {selectedEnrichment.data.zhiqiu_status.message}
                      </p>
                    ) : null}
                    {selectedEnrichment?.loading && !selectedEnrichment?.data ? (
                      <p className="d-inline-note">正在按主线核心标的拉取卖方一致预期与评级…</p>
                    ) : selectedEnrichment?.data?.consensus?.length ? (
                      <div className="rwb-hot-table-wrap">
                        <table className="rwb-hot-table">
                          <thead>
                            <tr>
                              <th>标的</th>
                              <th>机构 / 评级</th>
                              <th>目标价 / EPS</th>
                              <th>日期</th>
                            </tr>
                          </thead>
                          <tbody>
                            {selectedEnrichment.data.consensus.map((row, idx) => (
                              <tr key={`${row.symbol}-${idx}`}>
                                <td>
                                  <strong>{row.name}</strong>{' '}
                                  <span className="muted">{row.symbol}</span>
                                </td>
                                <td>
                                  {row.broker || '卖方'} {row.rating ? `· ${row.rating}` : ''}
                                </td>
                                <td>
                                  {row.target_price != null ? `目标 ${row.target_price}` : '—'}
                                  {row.eps_fy1 != null ? ` / EPS ${row.eps_fy1}` : ''}
                                </td>
                                <td>{row.published_at || '—'}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    ) : (
                      <p className="d-inline-note">
                        {selectedEnrichment?.error ||
                          '暂无近期卖方一致预期记录（白天 07:30–22:30 自动同步知丘数据）。'}
                      </p>
                    )}
                  </section>

                  {selectedCluster.chainSteps.length ? (
                    <section className="rwb-hot-section">
                      <h3>产业链传导链条</h3>
                      <div className="rwb-hot-chain-flow">
                        {selectedCluster.chainSteps.map((step, idx) => (
                          <div key={idx} className="rwb-hot-chain-step">
                            <span>环节 {idx + 1}</span>
                            <strong>{step}</strong>
                          </div>
                        ))}
                      </div>
                    </section>
                  ) : null}

                  <section className="rwb-hot-section">
                    <h3>市场共识、预期差与反方分歧</h3>
                    {selectedCluster.divergences.length ? (
                      <div className="rwb-hot-table-wrap">
                        <table className="rwb-hot-table">
                          <thead>
                            <tr>
                              <th>立场</th>
                              <th>核心论点与分歧</th>
                              <th>证伪 / 验证口径</th>
                            </tr>
                          </thead>
                          <tbody>
                            {selectedCluster.divergences.map((d, idx) => (
                              <tr key={idx}>
                                <td>
                                  <span className={`rwb-hot-stance is-${d.kind}`}>
                                    {d.kind === 'support'
                                      ? '支撑'
                                      : d.kind === 'counter'
                                        ? '反证'
                                        : '待验'}
                                  </span>
                                </td>
                                <td>{d.thesis}</td>
                                <td>{d.verify}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    ) : (
                      <p className="d-inline-note">暂无结构化分歧拆解，可点击右上角带入 Harness 生成预期差分析。</p>
                    )}
                  </section>

                  <section className="rwb-hot-section">
                    <h3>未来验证里程碑</h3>
                    {selectedCluster.milestones.length ? (
                      <div className="rwb-hot-table-wrap">
                        <table className="rwb-hot-table">
                          <thead>
                            <tr>
                              <th>阶段</th>
                              <th>关键事件 / 观测项</th>
                              <th>验证口径</th>
                            </tr>
                          </thead>
                          <tbody>
                            {selectedCluster.milestones.map((m, idx) => (
                              <tr key={idx}>
                                <td>
                                  <span className="rwb-hot-badge">{m.window}</span>
                                </td>
                                <td>{m.event}</td>
                                <td>{m.check}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    ) : (
                      <p className="d-inline-note">暂无明确验证节点。</p>
                    )}
                  </section>
                </article>

                <aside className="rwb-hot-detail-right" aria-label="相关资料与热点追溯">
                  <section className="rwb-news-side-card">
                    <div className="rwb-news-side-head">
                      <h2 className="rwb-news-side-title">近 24h 实时电报增量</h2>
                      <span className="rwb-hot-side-badge">
                        {selectedCluster.recentFlashes?.length || 0} 条脉冲
                      </span>
                    </div>
                    {selectedCluster.recentFlashes?.length ? (
                      <div className="rwb-hot-ref-list">
                        {selectedCluster.recentFlashes.slice(0, 6).map((fl) => (
                          <div key={fl.id} className="rwb-hot-ref-item">
                            <div className="rwb-hot-ref-meta">
                              <span className={`rwb-hot-badge${fl.origin === 'cls' ? ' is-cls' : ''}`}>
                                {fl.source || '快讯'}
                              </span>
                              {fl.matchReason ? (
                                <span className="rwb-hot-sub-hint">{fl.matchReason}</span>
                              ) : null}
                              {fl.publishedAt ? <time>{fl.publishedAt}</time> : null}
                            </div>
                            <strong>{fl.title}</strong>
                            {fl.summary ? <p>{fl.summary}</p> : null}
                          </div>
                        ))}
                      </div>
                    ) : (
                      <p className="d-inline-note">
                        近 24 小时财联社与实时雷达暂无新增直接命中电报。
                      </p>
                    )}
                  </section>

                  <section className="rwb-news-side-card">
                    <div className="rwb-news-side-head">
                      <h2 className="rwb-news-side-title">多源证据与研报</h2>
                      <a
                        className="d-text-button"
                        href={`#/intel/search?kind=research&q=${encodeURIComponent(selectedCluster.name)}`}
                      >
                        查研报 ↗
                      </a>
                    </div>
                    <div className="rwb-hot-ref-tabs" role="tablist" aria-label="证据来源切换">
                      <button
                        type="button"
                        role="tab"
                        aria-selected={detailRightTab === 'events'}
                        className={detailRightTab === 'events' ? 'active' : undefined}
                        onClick={() => setDetailRightTab('events')}
                      >
                        关联事件 ({selectedCluster.relatedEvents.length})
                      </button>
                      <button
                        type="button"
                        role="tab"
                        aria-selected={detailRightTab === 'reports'}
                        className={detailRightTab === 'reports' ? 'active' : undefined}
                        onClick={() => setDetailRightTab('reports')}
                      >
                        研报 & 纪要 ({selectedEnrichment?.data?.sell_side_reports?.length || 0})
                      </button>
                      <button
                        type="button"
                        role="tab"
                        aria-selected={detailRightTab === 'wechat'}
                        className={detailRightTab === 'wechat' ? 'active' : undefined}
                        onClick={() => setDetailRightTab('wechat')}
                      >
                        公众号热议 ({selectedEnrichment?.data?.wechat_articles?.length || 0})
                      </button>
                    </div>

                    {detailRightTab === 'events' ? (
                      <>
                        <div className="rwb-hot-ref-tabs rwb-hot-ref-subtabs">
                          {['全部', '支撑', '反证', '动态'].map((k) => (
                            <button
                              key={k}
                              type="button"
                              className={refKindFilter === k ? 'active' : undefined}
                              onClick={() => setRefKindFilter(k)}
                            >
                              {k}
                            </button>
                          ))}
                        </div>
                        <div className="rwb-hot-ref-list">
                          {selectedCluster.relatedEvents
                            .filter((ev) => refKindFilter === '全部' || ev.kind === refKindFilter)
                            .map((ev) => (
                              <div key={ev.id} className="rwb-hot-ref-item">
                                <div className="rwb-hot-ref-meta">
                                  <span className="rwb-hot-badge">{ev.kind}</span>
                                  {ev.publishedAt ? <time>{ev.publishedAt}</time> : null}
                                </div>
                                <strong>{ev.title}</strong>
                                {ev.summary ? <p>{ev.summary}</p> : null}
                              </div>
                            ))}
                          {!selectedCluster.relatedEvents.filter(
                            (ev) => refKindFilter === '全部' || ev.kind === refKindFilter,
                          ).length ? (
                            <p className="d-inline-note">该分类下暂无关联事件。</p>
                          ) : null}
                        </div>
                      </>
                    ) : detailRightTab === 'reports' ? (
                      <div className="rwb-hot-ref-list">
                        {selectedEnrichment?.loading && !selectedEnrichment?.data ? (
                          <p className="d-inline-note">正在加载知丘卖方研报与纪要…</p>
                        ) : selectedEnrichment?.data?.sell_side_reports?.length ? (
                          selectedEnrichment.data.sell_side_reports.map((rep, idx) => (
                            <div key={rep.id || idx} className="rwb-hot-ref-item is-report-card">
                              <div className="rwb-hot-ref-meta">
                                <span className="rwb-hot-badge">{rep.kind || '卖方研报'}</span>
                                {rep.broker ? (
                                  <span className="rwb-hot-ref-broker">{rep.broker}</span>
                                ) : null}
                                {rep.published_at ? <time>{rep.published_at}</time> : null}
                                <button
                                  type="button"
                                  className="rwb-hot-side-ask"
                                  onClick={() =>
                                    triggerQuickHarnessPrompt(
                                      rep.title,
                                      `${rep.broker || '卖方研报'}：${rep.summary || selectedCluster.thesis}`,
                                      selectedCluster.name,
                                    )
                                  }
                                >
                                  追问 ↗
                                </button>
                              </div>
                              <strong>{rep.title}</strong>
                              {rep.summary ? <p>{rep.summary}</p> : null}
                            </div>
                          ))
                        ) : (
                          <p className="d-inline-note">
                            {selectedEnrichment?.data?.zhiqiu_status?.message ||
                              '当前暂无匹配的卖方研报或纪要。'}
                          </p>
                        )}
                      </div>
                    ) : (
                      <div className="rwb-hot-ref-list">
                        {selectedEnrichment?.loading && !selectedEnrichment?.data ? (
                          <p className="d-inline-note">正在加载投研公众号文章…</p>
                        ) : selectedEnrichment?.data?.wechat_articles?.length ? (
                          selectedEnrichment.data.wechat_articles.map((art, idx) => {
                            const wxUrl = sanitizeHref(art.url || undefined);
                            return (
                              <div key={art.id || idx} className="rwb-hot-ref-item is-report-card">
                                <div className="rwb-hot-ref-meta">
                                  <span className="rwb-hot-badge">{art.account || '投研公众号'}</span>
                                  {art.published_at ? <time>{art.published_at}</time> : null}
                                  <button
                                    type="button"
                                    className="rwb-hot-side-ask"
                                    onClick={() =>
                                      triggerQuickHarnessPrompt(
                                        art.title,
                                        `${art.account || '公众号'}：${art.summary || selectedCluster.thesis}`,
                                        selectedCluster.name,
                                      )
                                    }
                                  >
                                    追问 ↗
                                  </button>
                                </div>
                                {wxUrl ? (
                                  <a href={wxUrl} {...safeExternalProps(wxUrl)}>
                                    <strong>{art.title}</strong>
                                  </a>
                                ) : (
                                  <strong>{art.title}</strong>
                                )}
                                {art.summary ? <p>{art.summary}</p> : null}
                              </div>
                            );
                          })
                        ) : (
                          <p className="d-inline-note">
                            {selectedEnrichment?.data?.zhiqiu_status?.message ||
                              '当前暂无匹配的投研公众号热议文章。'}
                          </p>
                        )}
                      </div>
                    )}
                  </section>

                  <section className="rwb-news-side-card">
                    <h2 className="rwb-news-side-title">热点演变追溯</h2>
                    {selectedCluster.relatedEvents.length ? (
                      <ol className="rwb-hot-trace-list">
                        {selectedCluster.relatedEvents.slice(0, 6).map((ev) => (
                          <li key={ev.id} className="rwb-hot-trace-item">
                            <time>{ev.publishedAt || '时间待核实'}</time>
                            <p>{ev.title}</p>
                          </li>
                        ))}
                      </ol>
                    ) : (
                      <p className="d-inline-note">暂无演变时间线记录。</p>
                    )}
                  </section>
                </aside>
              </div>
            </div>
          )}

          {compareDrawerOpen && compareClusters.length >= 2 ? (
            <div
              className="d-drawer-backdrop rwb-news-reader-backdrop"
              onClick={(e) => {
                if (e.target === e.currentTarget) setCompareDrawerOpen(false);
              }}
            >
              <aside className="d-drawer rwb-hot-compare-drawer" aria-label="主线横向赔率对比">
                <header className="rwb-aihot-drawer-head">
                  <div>
                    <h2>主线横向赔率对比（{compareClusters.length} 条）</h2>
                    <p className="muted small">
                      并排对比交易阶段、20日动量与超额、行业拥挤度及证伪锚点
                    </p>
                  </div>
                  <div className="rwb-hot-side-head-actions">
                    <Button variant="primary" size="sm" onClick={triggerCompareHarness}>
                      带入 Harness 对比决策 ↗
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => setCompareDrawerOpen(false)}
                    >
                      关闭
                    </Button>
                  </div>
                </header>
                <div className="rwb-aihot-drawer-body">
                  <div
                    className="rwb-hot-compare-grid"
                    style={{ gridTemplateColumns: `repeat(${compareClusters.length}, minmax(0, 1fr))` }}
                  >
                    {compareClusters.map((c) => {
                      const r5 = formatPctChip(c.market?.return5d);
                      const r1 = formatPctChip(c.market?.return1d);
                      const r20 = formatPctChip(c.market?.return20d);
                      const ex5 = formatPctChip(c.market?.excess5d);
                      const cp = c.tradingStage?.crowdingPct;
                      const cTone =
                        cp == null ? 'neutral' : cp >= 75 ? 'high' : cp >= 40 ? 'mid' : 'low';
                      return (
                        <section key={c.id} className="rwb-hot-compare-col">
                          <div className="rwb-hot-compare-col-head">
                            <div>
                              <span className="rwb-hot-side-rank">#{c.rank}</span>{' '}
                              <strong>{c.name}</strong>
                            </div>
                            {c.tradingStage ? (
                              <span className={`rwb-hot-stage-pill is-${c.tradingStage.tone}`}>
                                {c.tradingStage.label}
                              </span>
                            ) : null}
                          </div>

                          <div className="rwb-hot-compare-nums">
                            <div>
                              <span>5日</span>
                              <b className={r5 ? `is-${r5.tone}` : undefined}>{r5?.text || '—'}</b>
                            </div>
                            <div>
                              <span>1日</span>
                              <b className={r1 ? `is-${r1.tone}` : undefined}>{r1?.text || '—'}</b>
                            </div>
                            <div>
                              <span>超额</span>
                              <b className={ex5 ? `is-${ex5.tone}` : undefined}>{ex5?.text || '—'}</b>
                            </div>
                            <div>
                              <span>20日</span>
                              <b className={r20 ? `is-${r20.tone}` : undefined}>{r20?.text || '—'}</b>
                            </div>
                          </div>

                          <div className="rwb-hot-compare-block">
                            <span>行业拥挤度</span>
                            <div className="rwb-hot-tele-crowd-head">
                              <span>
                                {c.tradingStage?.industryName || '行业'}
                                {c.tradingStage?.crowdingDirection
                                  ? ` · ${c.tradingStage.crowdingDirection}`
                                  : ''}
                              </span>
                              <b>{cp != null ? `${Math.round(cp)}%` : '—'}</b>
                            </div>
                            {cp != null ? (
                              <span className={`rwb-hot-crowd-bar is-${cTone}`}>
                                <b style={{ width: `${Math.max(8, Math.min(100, cp))}%` }} />
                              </span>
                            ) : null}
                          </div>

                          <div className="rwb-hot-compare-block">
                            <span>核心买方逻辑</span>
                            <p>{c.thesis}</p>
                          </div>

                          <div className="rwb-hot-compare-block">
                            <span>核心受益标的</span>
                            <div className="rwb-news-stock-row">
                              {c.beneficiaries.slice(0, 4).map((b) => (
                                <a
                                  key={b.symbol}
                                  className="rwb-hot-stock-chip"
                                  href={buildDiscoveryAssetHref(
                                    b.symbol,
                                    b.market === 'INDEX' ? 'index' : 'stock',
                                    'overview',
                                  )}
                                >
                                  <span>{b.name}</span>
                                </a>
                              ))}
                            </div>
                          </div>

                          <div className="rwb-hot-compare-block">
                            <span>关键反证 / 分歧</span>
                            {c.divergences.length ? (
                              <ul className="rwb-hot-compare-list">
                                {c.divergences.slice(0, 3).map((d, di) => (
                                  <li key={di}>{d.thesis}</li>
                                ))}
                              </ul>
                            ) : (
                              <p className="muted">暂无记录</p>
                            )}
                          </div>

                          <button
                            type="button"
                            className="rwb-hot-side-link"
                            onClick={() => {
                              setCompareDrawerOpen(false);
                              setSelectedClusterId(c.id);
                              setRefKindFilter('全部');
                              setDetailRightTab('events');
                            }}
                          >
                            打开主线深度拆解 ›
                          </button>
                        </section>
                      );
                    })}
                  </div>
                </div>
              </aside>
            </div>
          ) : null}

          {aihotDrawer.open ? (
            <div
              className="d-drawer-backdrop rwb-news-reader-backdrop"
              onClick={(e) => {
                if (e.target === e.currentTarget) {
                  setAihotDrawer((prev) => ({ ...prev, open: false }));
                }
              }}
            >
              <aside className="d-drawer rwb-aihot-remote-drawer" aria-label="AIHOT 远程专题阅读">
                <header className="rwb-aihot-drawer-head">
                  <div>
                    <h2>
                      {aihotDrawer.mode === 'story'
                        ? aihotDrawer.story?.title || 'AIHOT 热点故事'
                        : `AIHOT ${aihotDrawer.kind === 'weekly' ? '周报' : aihotDrawer.kind === 'monthly' ? '月报' : '日报'}${aihotDrawer.digest?.date ? ` · ${aihotDrawer.digest.date}` : ''}`}
                    </h2>
                    <p className="muted small">来源：aihot.news 官方远程接口（免本机部署）</p>
                  </div>
                  <div className="rwb-hot-side-head-actions">
                    <div className="rwb-intel-mode-switch" role="group" aria-label="AIHOT 周期">
                      {(['daily', 'weekly', 'monthly'] as const).map((k) => (
                        <button
                          key={k}
                          type="button"
                          className={`rwb-intel-mode-btn${aihotDrawer.mode === 'digest' && aihotDrawer.kind === k ? ' is-active' : ''}`}
                          onClick={() => openAihotDigest(k)}
                        >
                          {k === 'daily' ? '日报' : k === 'weekly' ? '周报' : '月报'}
                        </button>
                      ))}
                    </div>
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => setAihotDrawer((prev) => ({ ...prev, open: false }))}
                    >
                      关闭
                    </Button>
                  </div>
                </header>
                <div className="rwb-aihot-drawer-body">
                  {aihotDrawer.loading ? (
                    <p className="d-inline-note">正在从 aihot.news 拉取最新内容…</p>
                  ) : aihotDrawer.error ? (
                    <StatusBanner tone="warning">{aihotDrawer.error}</StatusBanner>
                  ) : aihotDrawer.mode === 'story' && aihotDrawer.story ? (
                    <div className="rwb-aihot-drawer-content">
                      {aihotDrawer.story.why_hot ? (
                        <div className="rwb-hot-thesis-box">
                          <strong>热度动因：</strong>
                          <span>{aihotDrawer.story.why_hot}</span>
                        </div>
                      ) : null}
                      {aihotDrawer.story.digest ? (
                        <p className="rwb-aihot-lead">{aihotDrawer.story.digest}</p>
                      ) : null}
                      {aihotDrawer.story.timeline?.length ? (
                        <ol className="rwb-hot-trace-list">
                          {aihotDrawer.story.timeline.map((step, idx) => (
                            <li key={idx} className="rwb-hot-trace-item">
                              <time>
                                {step.published_at || '最新'} {step.source_name ? `· ${step.source_name}` : ''}
                              </time>
                              <p>
                                <strong>{step.title}</strong>
                              </p>
                              {step.summary ? <p className="muted">{step.summary}</p> : null}
                            </li>
                          ))}
                        </ol>
                      ) : null}
                    </div>
                  ) : aihotDrawer.digest ? (
                    <div className="rwb-aihot-drawer-content">
                      {aihotDrawer.digest.lead?.title ? (
                        <div className="rwb-hot-thesis-box">
                          <strong>头条导读 · {aihotDrawer.digest.lead.title}</strong>
                          {aihotDrawer.digest.lead.summary ? (
                            <p className="rwb-hot-recent-change">{aihotDrawer.digest.lead.summary}</p>
                          ) : null}
                        </div>
                      ) : null}
                      {(aihotDrawer.digest.sections || []).map((sec, sIdx) => (
                        <section key={sIdx} className="rwb-hot-section">
                          <h3>{sec.label}</h3>
                          <div className="rwb-hot-ref-list">
                            {sec.items.map((it, iIdx) => {
                              const href = sanitizeHref(it.original_url || it.aihot_url || undefined);
                              return (
                                <div key={it.id || iIdx} className="rwb-hot-ref-item">
                                  <div className="rwb-hot-ref-meta">
                                    {it.source_name ? (
                                      <span className="rwb-hot-badge">{it.source_name}</span>
                                    ) : null}
                                  </div>
                                  {href ? (
                                    <a href={href} {...safeExternalProps(href)}>
                                      <strong>{it.title}</strong>
                                    </a>
                                  ) : (
                                    <strong>{it.title}</strong>
                                  )}
                                  {it.summary ? <p>{it.summary}</p> : null}
                                </div>
                              );
                            })}
                          </div>
                        </section>
                      ))}
                    </div>
                  ) : null}
                </div>
              </aside>
            </div>
          ) : null}
        </div>
      ) : (
        <>
          <div className="hot-status">
            <span>{hot.view === 'research' ? '已保存研究与报告' : statusLabel}</span>
            <span className="muted">显示时区：{hot.timezone}</span>
            {hot.modelBlocked ? <span className="muted">模型未就绪，保留待处理资料</span> : null}
            <a className="d-text-button" href="#/settings/hot">
              运行配置
            </a>
            <Button
              variant="secondary"
              size="sm"
              data-hot-action="refresh"
              disabled={Boolean(props.loading)}
              onClick={() => (props.onHotAction ? props.onHotAction('refresh') : props.onRefresh?.())}
            >
              刷新读取
            </Button>
          </div>

          {props.error ? <StatusBanner tone="danger">{props.error}</StatusBanner> : null}
          {props.message ? <StatusBanner tone="info">{props.message}</StatusBanner> : null}
          {hot.pendingRequestId ? (
            <StatusBanner
              tone="warning"
              title="操作结果尚不确定"
              actions={
                <Button
                  size="sm"
                  variant="secondary"
                  data-hot-action="retry"
                  disabled={Boolean(props.busy)}
                  onClick={() => props.onHotAction?.('retry')}
                >
                  核对并重试原请求
                </Button>
              }
            >
              请求 {hot.pendingRequestId} 已保留。重试使用完全相同参数。
            </StatusBanner>
          ) : null}

          <nav className="hot-tabs" aria-label="热点视图">
            {HOT_TABS.map((t) => (
              <a
                key={t.id}
                href={`#/intel/hot?view=${t.id}`}
                className={hot.view === t.id ? 'active' : undefined}
                aria-current={hot.view === t.id ? 'page' : undefined}
              >
                {t.label}
              </a>
            ))}
          </nav>

      {hot.view === 'events' ? (
        <div data-hot-reader="true">
          <div className="hot-reader-toolbar">
            <nav className="hot-reader-channels" aria-label="研究频道">
              {[{ channelId: '', name: '全部频道' }, ...hot.channels].map((ch) => (
                <Button
                  key={ch.channelId || 'all'}
                  size="sm"
                  variant={hot.filters.channelId === ch.channelId ? 'primary' : 'ghost'}
                  pressed={(hot.filters.channelId || '') === ch.channelId}
                  data-hot-action="feed-channel"
                  data-channel={ch.channelId}
                  onClick={() =>
                    props.onHotAction?.('feed-channel', { channelId: ch.channelId })
                  }
                >
                  {ch.name}
                </Button>
              ))}
            </nav>
            <nav className="hot-reader-sorts" aria-label="排序方式">
              {(
                [
                  ['recent', '最近观察'],
                  ['importance', '研究重要性'],
                  ['heat', '传播热度'],
                ] as const
              ).map(([sortKey, sortLabel]) => {
                const sortDisabled = !hot.filters.channelId && sortKey !== 'recent';
                return (
                  <Button
                    key={sortKey}
                    size="sm"
                    variant={(hot.filters.sort || 'recent') === sortKey ? 'primary' : 'ghost'}
                    pressed={(hot.filters.sort || 'recent') === sortKey}
                    data-hot-action="feed-sort"
                    data-sort={sortKey}
                    disabled={sortDisabled}
                    onClick={() => props.onHotAction?.('feed-sort', { sort: sortKey })}
                  >
                    {sortLabel}
                  </Button>
                );
              })}
            </nav>
          </div>

          <details className="hot-reader-filter-panel">
            <summary>搜索、机构、资产与时间筛选</summary>
            <form
              className="hot-filters"
              data-hot-form="filters"
              onSubmit={(e) => {
                e.preventDefault();
                props.onHotSubmit?.('filters', filterDraft);
              }}
            >
              <label>
                频道
                <Select
                  name="channelId"
                  value={filterDraft.channelId}
                  onChange={(e) =>
                    setFilterDraft({ ...filterDraft, channelId: e.currentTarget.value })
                  }
                >
                  <option value="">全部频道</option>
                  {hot.channels.map((ch) => (
                    <option key={ch.channelId} value={ch.channelId}>
                      {ch.name}
                    </option>
                  ))}
                </Select>
              </label>
              <label>
                排序
                <Select
                  name="sort"
                  value={filterDraft.sort}
                  onChange={(e) =>
                    setFilterDraft({ ...filterDraft, sort: e.currentTarget.value })
                  }
                >
                  <option value="recent">最近观察</option>
                  <option value="importance">研究重要性</option>
                  <option value="heat">传播热度</option>
                </Select>
              </label>
              <label>
                开始日期
                <input
                  name="from"
                  type="date"
                  value={filterDraft.from}
                  onChange={(e) =>
                    setFilterDraft({ ...filterDraft, from: e.currentTarget.value })
                  }
                />
              </label>
              <label>
                结束日期
                <input
                  name="to"
                  type="date"
                  value={filterDraft.to}
                  onChange={(e) =>
                    setFilterDraft({ ...filterDraft, to: e.currentTarget.value })
                  }
                />
              </label>
              <label>
                关键词
                <input
                  name="q"
                  value={filterDraft.q}
                  onChange={(e) =>
                    setFilterDraft({ ...filterDraft, q: e.currentTarget.value })
                  }
                />
              </label>
              <label>
                主题
                <input
                  name="topic"
                  value={filterDraft.topic}
                  onChange={(e) =>
                    setFilterDraft({ ...filterDraft, topic: e.currentTarget.value })
                  }
                />
              </label>
              <label>
                机构
                <input
                  name="institution"
                  value={filterDraft.institution}
                  onChange={(e) =>
                    setFilterDraft({ ...filterDraft, institution: e.currentTarget.value })
                  }
                />
              </label>
              <label>
                资产
                <input
                  name="asset"
                  value={filterDraft.asset}
                  onChange={(e) =>
                    setFilterDraft({ ...filterDraft, asset: e.currentTarget.value })
                  }
                />
              </label>
              <Button type="submit" variant="primary" disabled={Boolean(props.loading)}>
                筛选
              </Button>
            </form>
          </details>

          <div className="hot-layout">
            <div>
              {hot.events.length ? (
                hot.events.map((ev: HotEventCardModel) => {
                  const score = ev.channelScores?.[0];
                  return (
                    <article key={ev.canonicalId} className="hot-card">
                      <h2>
                        <button
                          type="button"
                          className="hot-event-title"
                          data-hot-action="detail"
                          data-event={ev.canonicalId}
                          onClick={() =>
                            props.onHotAction?.('detail', { eventId: ev.canonicalId })
                          }
                        >
                          {ev.title}
                        </button>
                      </h2>
                      {ev.summary ? <p>{ev.summary}</p> : null}
                      <dl className="hot-reader-scores">
                        <div>
                          <dt>传播热度</dt>
                          <dd>{score?.heat ?? '—'}</dd>
                        </div>
                        <div>
                          <dt>研究重要性</dt>
                          <dd>{score?.importance ?? '—'}</dd>
                        </div>
                        <div>
                          <dt>信息增量</dt>
                          <dd>{score?.increment ?? '—'}</dd>
                        </div>
                        <div>
                          <dt>相关性</dt>
                          <dd>{score?.relevance ?? '—'}</dd>
                        </div>
                      </dl>
                      <footer className="button-row">
                        <span className="muted small">
                          {ev.materialCount ?? 0} 份报道 · {ev.occurredAt || '时间未知'}
                        </span>
                        <Button
                          size="sm"
                          variant="ghost"
                          data-hot-action="detail"
                          onClick={() =>
                            props.onHotAction?.('detail', { eventId: ev.canonicalId })
                          }
                        >
                          查看来源与进展 →
                        </Button>
                      </footer>
                    </article>
                  );
                })
              ) : (
                <StateView
                  variant={props.loading ? 'loading' : 'empty'}
                  title={props.loading ? '正在读取资料…' : '此范围暂无事件'}
                >
                  <p>
                    {hot.modelBlocked
                      ? '资料可以继续采集，模型条件满足后再处理。'
                      : '配置 Hot 后，真实事件会显示在这里。'}
                  </p>
                </StateView>
              )}
              {hot.hasMore ? (
                <Button
                  variant="secondary"
                  data-hot-action="more"
                  onClick={() => props.onHotAction?.('more')}
                >
                  下一页事件
                </Button>
              ) : null}
            </div>
            {hot.detail ? renderDetailSection(hot.detail) : null}
          </div>
        </div>
      ) : null}

      {hot.view === 'follows' ? (
        <div data-hot-follow="list">
          <div className="hot-source-grid">
            {(hot.follows || []).length ? (
              (hot.follows || []).map((f) => (
                <article key={f.followId} className="hot-card" data-hot-follow={f.followId}>
                  <h2>{f.name}</h2>
                  <p>
                    {f.kind} · {f.target}
                  </p>
                  <p className="small muted">
                    版本 {f.version} · {f.enabled ? '已关注' : '已暂停'}
                  </p>
                  <div className="button-row">
                    <Button
                      size="sm"
                      variant="secondary"
                      data-hot-action="open-follow"
                      onClick={() =>
                        props.onHotAction?.('open-follow', { followId: f.followId })
                      }
                    >
                      查看已有事件
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      data-hot-action="toggle-follow"
                      disabled={disabled}
                      onClick={() =>
                        props.onHotAction?.('toggle-follow', { followId: f.followId })
                      }
                    >
                      {f.enabled ? '暂停关注' : '恢复关注'}
                    </Button>
                  </div>
                </article>
              ))
            ) : (
              <p className="muted">暂无关注。</p>
            )}
          </div>
          <form
            data-hot-form="follow"
            onSubmit={(e) => {
              e.preventDefault();
              props.onHotSubmit?.('follow', followForm);
            }}
          >
            <h2>新增关注</h2>
            <label>
              关注类型
              <Select
                name="kind"
                value={followForm.kind}
                onChange={(e) =>
                  setFollowForm({ ...followForm, kind: e.currentTarget.value })
                }
              >
                <option value="channel">频道</option>
                <option value="event">事件</option>
                <option value="keyword">关键词</option>
                <option value="institution">机构</option>
                <option value="asset">资产</option>
              </Select>
            </label>
            <label>
              目标
              <input
                name="target"
                required
                value={followForm.target}
                onChange={(e) =>
                  setFollowForm({ ...followForm, target: e.currentTarget.value })
                }
              />
            </label>
            <label>
              关注名称
              <input
                name="name"
                required
                value={followForm.name}
                onChange={(e) =>
                  setFollowForm({ ...followForm, name: e.currentTarget.value })
                }
              />
            </label>
            <label>
              关注理由
              <textarea
                name="reason"
                required
                rows={2}
                value={followForm.reason}
                onChange={(e) =>
                  setFollowForm({ ...followForm, reason: e.currentTarget.value })
                }
              />
            </label>
            <Button type="submit" variant="primary" disabled={disabled}>
              保存关注
            </Button>
          </form>
        </div>
      ) : null}

      {hot.view === 'briefs' ? (
        <div data-hot-brief="list">
          <div className="hot-source-grid">
            {(hot.briefs || []).length ? (
              (hot.briefs || []).map((b) => (
                <article
                  key={`${b.briefId}-${b.version}`}
                  className="hot-card"
                  data-hot-brief={b.briefId}
                >
                  <h2>
                    {b.channelId} · 简报版本 {b.version}
                  </h2>
                  <p>选材截止 {b.cutoff}</p>
                  <Button
                    variant="secondary"
                    size="sm"
                    data-hot-action="open-brief"
                    onClick={() =>
                      props.onHotAction?.('open-brief', {
                        briefId: b.briefId,
                        version: String(b.version),
                      })
                    }
                  >
                    查看冻结简报
                  </Button>
                </article>
              ))
            ) : (
              <p className="muted">暂无已保存简报。打开事件详情可显式生成。</p>
            )}
          </div>
          {hot.briefHasMore ? (
            <Button
              variant="secondary"
              size="sm"
              data-hot-action="more-briefs"
              disabled={Boolean(props.loading)}
              onClick={() => props.onHotAction?.('more-briefs')}
            >
              更多已保存简报
            </Button>
          ) : null}
        </div>
      ) : null}

      {hot.view === 'research' ? (
        <div data-hot-research="list">
          <div className="hot-source-grid">
            {(hot.researchRows || []).length ? (
              (hot.researchRows || []).map((row) => (
                <article key={row.runId} className="hot-card" data-hot-research={row.runId}>
                  <h2>{row.title}</h2>
                  <p>
                    <strong>{row.runState}</strong> · {row.deliveryState}
                  </p>
                  <div className="button-row">
                    {(row.artifacts || []).map((file) => {
                      const safeUrl = sanitizeHref(file.url);
                      return safeUrl ? (
                        <a
                          key={file.id}
                          className="rwb-button"
                          data-variant="secondary"
                          href={safeUrl}
                          download
                        >
                          下载 {file.name}
                        </a>
                      ) : (
                        <span key={file.id}>{file.name}</span>
                      );
                    })}
                    <Button
                      size="sm"
                      variant="ghost"
                      data-hot-action="refresh-run"
                      disabled={disabled}
                      onClick={() =>
                        props.onHotAction?.('refresh-run', { runId: row.runId })
                      }
                    >
                      核对运行状态
                    </Button>
                  </div>
                </article>
              ))
            ) : (
              <p className="muted">暂无已保存的 Hot 研究。冻结简报后可继续研究。</p>
            )}
          </div>
          {hot.researchHasMore ? (
            <Button
              variant="secondary"
              size="sm"
              data-hot-action="more-research"
              disabled={Boolean(props.loading)}
              onClick={() => props.onHotAction?.('more-research')}
            >
              更多研究记录
            </Button>
          ) : null}
          {hot.researchDraft?.state === 'snapshot_ready' ? (
            <form
              data-hot-form="research-execute"
              data-hot-research="execute"
              onSubmit={(e) => {
                e.preventDefault();
                props.onHotSubmit?.('research-execute', {
                  runId: hot.researchDraft!.runId,
                  question: researchQuestion,
                });
              }}
            >
              <h3>提交研究问题</h3>
              <label>
                研究问题
                <textarea
                  name="question"
                  required
                  rows={3}
                  value={researchQuestion}
                  onChange={(e) => setResearchQuestion(e.currentTarget.value)}
                />
              </label>
              <Button type="submit" variant="primary" disabled={disabled}>
                开始研究（使用现有额度）
              </Button>
            </form>
          ) : null}
        </div>
      ) : null}

      {hot.view === 'sources' ? (
        <div className="hot-source-grid">
          {(hot.sources || []).map((src) => {
            const catalogAllowed = src.catalogActivationAllowed !== false;
            const draft = sourceDrafts[src.id] || {
              enabled: src.enabled ? 'true' : 'false',
              frequencySeconds: String(src.frequencySeconds ?? 0),
              useCatalog: false,
              reason: '',
            };
            return (
              <article key={src.id} className="hot-card">
                <h2>{src.name || src.id}</h2>
                <p>
                  {src.enabled ? '启用' : '暂停'} · {src.coverage || '状态未核验'}
                </p>
                <Button
                  size="sm"
                  variant="secondary"
                  data-hot-action="source-toggle"
                  disabled={disabled}
                  onClick={() =>
                    props.onHotAction?.('source-toggle', { sourceId: src.id })
                  }
                >
                  {src.enabled ? '暂停来源' : '启用来源'}
                </Button>
                <form
                  data-hot-form="source"
                  onSubmit={(e) => {
                    e.preventDefault();
                    const allowCatalog = catalogAllowed && draft.useCatalog;
                    props.onHotSubmit?.('source', {
                      sourceId: src.id,
                      enabled: draft.enabled,
                      frequencySeconds: draft.frequencySeconds,
                      useCatalog: allowCatalog ? 'true' : 'false',
                      reason: draft.reason,
                    });
                  }}
                >
                  <input type="hidden" name="sourceId" value={src.id} />
                  <label>
                    来源开关
                    <Select
                      name="enabled"
                      value={draft.enabled}
                      onChange={(e) =>
                        setSourceDrafts({
                          ...sourceDrafts,
                          [src.id]: { ...draft, enabled: e.currentTarget.value },
                        })
                      }
                    >
                      <option value="true">启用</option>
                      <option value="false">暂停</option>
                    </Select>
                  </label>
                  <label>
                    采集间隔（秒，0 使用默认值）
                    <input
                      name="frequencySeconds"
                      type="number"
                      min="0"
                      max="86400"
                      step="1"
                      required
                      value={draft.frequencySeconds}
                      onChange={(e) =>
                        setSourceDrafts({
                          ...sourceDrafts,
                          [src.id]: { ...draft, frequencySeconds: e.currentTarget.value },
                        })
                      }
                    />
                  </label>
                  <label className="small">
                    <input
                      type="checkbox"
                      name="useCatalog"
                      disabled={!catalogAllowed}
                      checked={Boolean(catalogAllowed && draft.useCatalog)}
                      onChange={(e) =>
                        setSourceDrafts({
                          ...sourceDrafts,
                          [src.id]: { ...draft, useCatalog: e.currentTarget.checked },
                        })
                      }
                    />{' '}
                    按目录授权启用采集
                  </label>
                  <label>
                    目录激活理由
                    <textarea
                      name="reason"
                      rows={2}
                      maxLength={1000}
                      required={Boolean(catalogAllowed && draft.useCatalog)}
                      value={draft.reason}
                      onChange={(e) =>
                        setSourceDrafts({
                          ...sourceDrafts,
                          [src.id]: { ...draft, reason: e.currentTarget.value },
                        })
                      }
                    />
                  </label>
                  <Button type="submit" size="sm" variant="primary" disabled={disabled}>
                    保存来源配置
                  </Button>
                </form>
              </article>
            );
          })}
        </div>
      ) : null}

      {hot.view === 'channels' ? (
        <div>
          <div className="hot-source-grid">
            {hot.channels.map((ch) => (
              <article key={ch.channelId} className="hot-card">
                <h2>{ch.name}</h2>
                <p>
                  版本 {ch.version} · {ch.channelId}
                </p>
                <p>{ch.topics.join('、')}</p>
                <Button
                  size="sm"
                  variant="secondary"
                  data-hot-action="edit-channel"
                  disabled={disabled}
                  onClick={() =>
                    props.onHotAction?.('edit-channel', { channelId: ch.channelId })
                  }
                >
                  编辑频道
                </Button>
              </article>
            ))}
          </div>
          <form
            data-hot-form="channel"
            onSubmit={(e) => {
              e.preventDefault();
              props.onHotSubmit?.('channel', channelForm);
            }}
          >
            <h2>{hot.editChannel ? '修改频道' : '新增频道'}</h2>
            <label>
              频道 ID
              <input
                name="channelId"
                required
                value={channelForm.channelId}
                readOnly={Boolean(hot.editChannel)}
                onChange={(e) =>
                  setChannelForm({ ...channelForm, channelId: e.currentTarget.value })
                }
              />
            </label>
            <label>
              版本化配置
              <textarea
                name="config"
                rows={8}
                value={channelForm.config}
                onChange={(e) =>
                  setChannelForm({ ...channelForm, config: e.currentTarget.value })
                }
              />
            </label>
            <Button type="submit" variant="primary" disabled={disabled}>
              保存频道
            </Button>
          </form>
        </div>
      ) : null}

      {hot.view === 'plans' ? (
        <div className="hot-plans-section">
          <div className="hot-source-grid">
            {(hot.plans || []).length ? (
              (hot.plans || []).map((plan) => (
                <article key={plan.planId} className="hot-card">
                  <h2>{plan.name}</h2>
                  <p>
                    {plan.enabled ? '已启用' : '已停用'} · 版本 {plan.version}
                  </p>
                  {plan.scheduleLabel ? <p>{plan.scheduleLabel}</p> : null}
                  <div className="button-row">
                    <Button
                      size="sm"
                      variant="secondary"
                      data-hot-action="toggle-plan"
                      data-plan={plan.planId}
                      disabled={disabled}
                      onClick={() =>
                        props.onHotAction?.('toggle-plan', { planId: plan.planId })
                      }
                    >
                      {plan.enabled ? '停用计划' : '启用计划'}
                    </Button>
                    <Button
                      size="sm"
                      variant="secondary"
                      data-hot-action="edit-plan"
                      data-plan={plan.planId}
                      disabled={disabled}
                      onClick={() => {
                        setPlanForm({
                          name: plan.name,
                          channelId:
                            plan.channelId ||
                            hot.filters.channelId ||
                            hot.channels[0]?.channelId ||
                            '',
                          firstRunAt: toLocalDatetimeInput(plan.firstRunAt),
                          intervalSeconds: String(plan.intervalSeconds ?? 86400),
                          windowSeconds: String(plan.windowSeconds ?? 86400),
                          maxEvents: String(plan.maxEvents ?? 10),
                          timezone: plan.timezone || hot.timezone || 'Asia/Shanghai',
                          sort: plan.sort || 'importance',
                          enabled: Boolean(plan.enabled),
                          reason: '',
                        });
                        props.onHotAction?.('edit-plan', { planId: plan.planId });
                      }}
                    >
                      编辑计划
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      data-hot-action="plan-runs"
                      data-plan={plan.planId}
                      disabled={disabled}
                      onClick={() =>
                        props.onHotAction?.('plan-runs', { planId: plan.planId })
                      }
                    >
                      查看周期运行
                    </Button>
                  </div>
                </article>
              ))
            ) : (
              <p className="muted">暂无周期简报。</p>
            )}
          </div>
          <form
            data-hot-form="brief-plan"
            onSubmit={(e) => {
              e.preventDefault();
              props.onHotSubmit?.('brief-plan', {
                ...planForm,
                enabled: planForm.enabled ? 'true' : 'false',
              });
            }}
          >
            <h2>{hot.editPlan ? '编辑周期简报' : '新建周期简报'}</h2>
            <label>
              名称
              <input
                name="name"
                required
                maxLength={120}
                value={planForm.name}
                onChange={(e) => setPlanForm({ ...planForm, name: e.currentTarget.value })}
              />
            </label>
            <label>
              频道
              <Select
                name="channelId"
                required
                value={planForm.channelId}
                onChange={(e) =>
                  setPlanForm({ ...planForm, channelId: e.currentTarget.value })
                }
              >
                {hot.channels.map((ch) => (
                  <option key={ch.channelId} value={ch.channelId}>
                    {ch.name}
                  </option>
                ))}
              </Select>
            </label>
            <label>
              首次触发时间
              <input
                name="firstRunAt"
                type="datetime-local"
                step="1"
                required
                value={planForm.firstRunAt}
                onChange={(e) =>
                  setPlanForm({ ...planForm, firstRunAt: e.currentTarget.value })
                }
              />
            </label>
            <label>
              执行间隔（秒）
              <input
                name="intervalSeconds"
                type="number"
                min="60"
                max="604800"
                required
                value={planForm.intervalSeconds}
                onChange={(e) =>
                  setPlanForm({ ...planForm, intervalSeconds: e.currentTarget.value })
                }
              />
            </label>
            <label>
              选材窗口（秒）
              <input
                name="windowSeconds"
                type="number"
                min="60"
                max="31622400"
                required
                value={planForm.windowSeconds}
                onChange={(e) =>
                  setPlanForm({ ...planForm, windowSeconds: e.currentTarget.value })
                }
              />
            </label>
            <label>
              事件上限
              <input
                name="maxEvents"
                type="number"
                min="1"
                max="20"
                required
                value={planForm.maxEvents}
                onChange={(e) =>
                  setPlanForm({ ...planForm, maxEvents: e.currentTarget.value })
                }
              />
            </label>
            <label>
              显示时区
              <input
                name="timezone"
                required
                maxLength={80}
                value={planForm.timezone}
                onChange={(e) =>
                  setPlanForm({ ...planForm, timezone: e.currentTarget.value })
                }
              />
            </label>
            <label>
              选材排序
              <Select
                name="sort"
                value={planForm.sort}
                onChange={(e) => setPlanForm({ ...planForm, sort: e.currentTarget.value })}
              >
                <option value="importance">研究重要性</option>
                <option value="heat">传播热度</option>
                <option value="recent">最近观察记录</option>
              </Select>
            </label>
            <label>
              修改理由
              <textarea
                name="reason"
                rows={2}
                required
                maxLength={1000}
                value={planForm.reason}
                onChange={(e) => setPlanForm({ ...planForm, reason: e.currentTarget.value })}
              />
            </label>
            <div className="button-row">
              <Button type="submit" variant="primary" disabled={disabled}>
                {hot.editPlan ? '保存计划' : '保存为停用计划'}
              </Button>
              <Button
                type="button"
                variant="ghost"
                data-hot-action="new-plan"
                disabled={disabled}
                onClick={() => {
                  setPlanForm({
                    name: '频道周期简报',
                    channelId: hot.filters.channelId || hot.channels[0]?.channelId || '',
                    firstRunAt: '',
                    intervalSeconds: '86400',
                    windowSeconds: '86400',
                    maxEvents: '10',
                    timezone: hot.timezone || 'Asia/Shanghai',
                    sort: 'importance',
                    enabled: false,
                    reason: '',
                  });
                  props.onHotAction?.('new-plan');
                }}
              >
                新建另一计划
              </Button>
            </div>
          </form>
          {hot.selectedPlanId ? (
            <section className="hot-plan-runs">
              <h3>周期运行 · {hot.selectedPlanId}</h3>
              {(hot.planRuns || []).length ? (
                <div className="hot-source-grid">
                  {(hot.planRuns || []).map((run) => (
                    <article key={run.runId} className="hot-card">
                      <h4>{run.status}</h4>
                      <p className="small muted">
                        运行 {run.runId}
                        {run.createdAt ? ` · ${run.createdAt}` : ''}
                      </p>
                      {run.summary ? <p className="small">{run.summary}</p> : null}
                    </article>
                  ))}
                </div>
              ) : (
                <p className="muted small">暂无保存的运行；读取页面不会触发计划。</p>
              )}
            </section>
          ) : null}
        </div>
      ) : null}

      {hot.brief ? (
        <aside className="hot-detail" data-hot-brief={hot.brief.briefId}>
          <header>
            <h2>冻结简报 · 版本 {hot.brief.version}</h2>
            <Button
              size="sm"
              variant="ghost"
              data-hot-action="close-brief"
              onClick={() => props.onHotAction?.('close-brief')}
            >
              关闭简报
            </Button>
          </header>
          <p>
            截止 {hot.brief.cutoff} · 频道 {hot.brief.channelId}
          </p>
          <div className="button-row">
            {sanitizeHref(hot.brief.markdownUrl) ? (
              <a
                className="rwb-button"
                data-variant="secondary"
                href={sanitizeHref(hot.brief.markdownUrl)}
                download
              >
                下载 Markdown
              </a>
            ) : null}
            {sanitizeHref(hot.brief.docxUrl) ? (
              <a
                className="rwb-button"
                data-variant="secondary"
                href={sanitizeHref(hot.brief.docxUrl)}
                download
              >
                下载 DOCX
              </a>
            ) : null}
          </div>
          {briefMaterials.length ? (
            <form
              data-hot-form="research-prepare"
              data-hot-research="prepare"
              onSubmit={(e) => {
                e.preventDefault();
                props.onHotSubmit?.('research-prepare', {
                  materialIds: selectedBriefMaterials,
                  targetMode: researchMode,
                });
              }}
            >
              <h3>继续研究</h3>
              {briefMaterials.map((item) => (
                <label key={item.materialId}>
                  <input
                    type="checkbox"
                    name="materialIds"
                    data-hot-material={item.materialId}
                    checked={selectedBriefMaterials.includes(item.materialId)}
                    onChange={(e) => {
                      const checked = e.currentTarget.checked;
                      setSelectedBriefMaterials((prev) =>
                        checked
                          ? [...new Set([...prev, item.materialId])]
                          : prev.filter((id) => id !== item.materialId),
                      );
                    }}
                  />{' '}
                  {item.title} · 版本 {item.revision}
                </label>
              ))}
              <label>
                研究模式
                <Select
                  name="targetMode"
                  value={researchMode}
                  onChange={(e) =>
                    setResearchMode(e.currentTarget.value === 'claw' ? 'claw' : 'fingpt')
                  }
                >
                  <option value="fingpt">FinGPT</option>
                  <option value="claw">Claw</option>
                </Select>
              </label>
              <Button type="submit" variant="primary" disabled={disabled}>
                冻结所选资料并准备研究
              </Button>
            </form>
          ) : null}
        </aside>
      ) : null}
        </>
      )}
    </section>
  );
}

function DossierWorkspaceView({ props }: { props: IntelWorkspaceProps }) {
  const dossiers = props.dossiers;
  const [formState, setFormState] = useState<Record<string, string>>(
    dossiers?.formValues || {},
  );
  const [handoffMethod, setHandoffMethod] = useState(
    dossiers?.handoffAction || 'update_view',
  );

  useEffect(() => {
    setFormState(dossiers?.formValues || {});
  }, [dossiers?.activeForm, dossiers?.selectedId]);

  if (!dossiers) return null;

  const detail: DossierDetailModel | null | undefined = dossiers.detail;
  const busy = Boolean(props.busy || detail?.archived);

  const jumpToSection = (secId: string) => {
    props.onDossierAction?.('section', { section: secId });
    const el = document.getElementById(`dossier-${secId}`);
    el?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  const renderForm = () => {
    const formName = dossiers.activeForm;
    if (!formName) return null;
    if (dossiers.review?.name === formName) {
      return (
        <section className="dossier-editor" aria-label="归档预览">
          <h3>归档预览</h3>
          <p>
            归入档案：{detail?.title} · 当前预览版本 {dossiers.review.revision ?? '—'}
          </p>
          <p>来源会话：{dossiers.review.values.source_session_id}</p>
          <p>
            类型／引用：{dossiers.review.values.type} ·{' '}
            {dossiers.review.values.reference_id || '由 Host 解析'}
          </p>
          <div className="button-row">
            <Button
              variant="primary"
              size="sm"
              disabled={Boolean(props.busy)}
              onClick={() => props.onDossierAction?.('confirm-import')}
            >
              确认写入新版本
            </Button>
            <Button
              variant="secondary"
              size="sm"
              disabled={Boolean(props.busy)}
              onClick={() => props.onDossierAction?.('edit-import')}
            >
              返回编辑
            </Button>
          </div>
        </section>
      );
    }

    return (
      <form
        className="dossier-editor"
        data-dossier-form={formName}
        onSubmit={(e) => {
          e.preventDefault();
          props.onDossierSubmit?.(formName, formState);
        }}
      >
        <h3>
          {formName === 'create'
            ? '新建长期研究档案'
            : formName === 'record'
              ? '新增或修订研究记录'
              : formName === 'evidence'
                ? '从原会话归入证据'
                : '关联已有研究成果'}
        </h3>
        <div className="dossier-form-grid">
          {formName === 'create' ? (
            <>
              <label>
                档案名称
                <input
                  name="title"
                  required
                  value={formState.title || ''}
                  onChange={(e) => setFormState({ ...formState, title: e.currentTarget.value })}
                />
              </label>
              <label>
                研究对象
                <Select
                  name="kind"
                  value={formState.kind || 'company'}
                  onChange={(e) => setFormState({ ...formState, kind: e.currentTarget.value })}
                >
                  <option value="company">公司</option>
                  <option value="industry">行业</option>
                  <option value="theme">主题</option>
                </Select>
              </label>
              <label>
                规范身份／分类代码
                <input
                  name="key"
                  required
                  value={formState.key || ''}
                  onChange={(e) => setFormState({ ...formState, key: e.currentTarget.value })}
                />
              </label>
              <label>
                对象名称
                <input
                  name="label"
                  required
                  value={formState.label || ''}
                  onChange={(e) => setFormState({ ...formState, label: e.currentTarget.value })}
                />
              </label>
            </>
          ) : null}
          {formName === 'record' ? (
            <>
              <label>
                记录类型
                <Select
                  name="kind"
                  value={formState.kind || 'opinion'}
                  onChange={(e) => setFormState({ ...formState, kind: e.currentTarget.value })}
                >
                  <option value="opinion">观点</option>
                  <option value="catalyst">催化剂</option>
                  <option value="risk">风险</option>
                  <option value="note">研究笔记</option>
                </Select>
              </label>
              <label>
                验证状态
                <Select
                  name="state"
                  value={formState.state || 'open'}
                  onChange={(e) => setFormState({ ...formState, state: e.currentTarget.value })}
                >
                  {Object.entries(DOSSIER_STATE_LABELS).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </Select>
              </label>
              <label>
                标题
                <input
                  name="title"
                  required
                  value={formState.title || ''}
                  onChange={(e) => setFormState({ ...formState, title: e.currentTarget.value })}
                />
              </label>
              <label className="dossier-wide">
                判断与待验证假设
                <textarea
                  name="body"
                  rows={3}
                  required
                  value={formState.body || ''}
                  onChange={(e) => setFormState({ ...formState, body: e.currentTarget.value })}
                />
              </label>
              <label className="dossier-wide">
                本次记录／修订原因
                <textarea
                  name="reason"
                  rows={2}
                  required
                  value={formState.reason || ''}
                  onChange={(e) => setFormState({ ...formState, reason: e.currentTarget.value })}
                />
              </label>
            </>
          ) : null}
          {formName === 'evidence' || formName === 'link' ? (
            <>
              <label>
                来源会话 ID
                <input
                  name="source_session_id"
                  required
                  value={formState.source_session_id || ''}
                  onChange={(e) =>
                    setFormState({ ...formState, source_session_id: e.currentTarget.value })
                  }
                />
              </label>
              <label>
                材料类型
                <Select
                  name="type"
                  value={formState.type || (formName === 'evidence' ? 'dataset' : 'report')}
                  onChange={(e) => setFormState({ ...formState, type: e.currentTarget.value })}
                >
                  {formName === 'evidence' ? (
                    <>
                      <option value="dataset">数据快照</option>
                      <option value="file">文件</option>
                      <option value="source">网页来源</option>
                    </>
                  ) : (
                    <>
                      <option value="report">报告</option>
                      <option value="file">计算底稿／附件</option>
                      <option value="session">研究会话</option>
                    </>
                  )}
                </Select>
              </label>
              <label className="dossier-wide">
                来源 ID／会话内文件路径
                <input
                  name="reference_id"
                  value={formState.reference_id || ''}
                  onChange={(e) =>
                    setFormState({ ...formState, reference_id: e.currentTarget.value })
                  }
                />
              </label>
            </>
          ) : null}
        </div>
        <div className="button-row">
          <Button type="submit" variant="primary" size="sm" disabled={Boolean(props.busy)}>
            {props.busy
              ? '保存中…'
              : formName === 'evidence' || formName === 'link'
                ? '预览归档'
                : '保存新版本'}
          </Button>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => props.onDossierAction?.('form', { form: formName })}
          >
            收起（保留输入）
          </Button>
        </div>
      </form>
    );
  };

  return (
    <div
      className="dossier-workspace"
      data-dossier-workspace="true"
      aria-busy={Boolean(props.loading || props.busy)}
    >
      <IntelNavStrip tabs={props.navTabs} />

      <div className="dossier-status" aria-live="polite">
        {props.error ? <StatusBanner tone="danger">{props.error}</StatusBanner> : null}
        {props.message ? <StatusBanner tone="success">{props.message}</StatusBanner> : null}
      </div>

      <div className="button-row">
        <Button
          variant="secondary"
          size="sm"
          data-dossier-refresh=""
          data-dossier-action="refresh"
          disabled={Boolean(props.loading || props.busy)}
          onClick={() =>
            props.onDossierAction ? props.onDossierAction('refresh') : props.onRefresh?.()
          }
        >
          刷新档案与状态
        </Button>
      </div>

      {dossiers.forbidden ? (
        <StateView
          variant="error"
          title="没有权限读取这部分档案"
        >
          <p>请重新登录或核对来源授权。</p>
        </StateView>
      ) : dossiers.mode === 'signals' ? (
        <>
          <div className="rwb-sticky-page-head">
            <header className="page-header">
              <div>
                <span className="eyebrow">RESEARCH INTELLIGENCE</span>
                <h1>机会与风险</h1>
                <p className="muted">关注对象的证据变化与待验证信号；扫描不会自动改写观点。</p>
              </div>
            </header>
          </div>
          <div className="dossier-signal-filters">
            <label>
              关键词
              <input
                id="dossier-signal-query"
                type="search"
                data-dossier-filter="query"
                value={dossiers.query}
                onChange={(e) => props.onDossierFilterChange?.('query', e.currentTarget.value)}
              />
            </label>
            <label>
              信号类型
              <Select
                id="dossier-signal-kind"
                data-dossier-filter="signalKind"
                value={dossiers.signalKind}
                onChange={(e) =>
                  props.onDossierFilterChange?.('signalKind', e.currentTarget.value)
                }
              >
                <option value="all">全部</option>
                <option value="review">待研究</option>
                <option value="signal">研究线索</option>
                <option value="opportunity">机会</option>
                <option value="risk">风险</option>
                <option value="catalyst">催化剂</option>
              </Select>
            </label>
            <a className="rwb-button" data-variant="secondary" href="#/frameworks/entities">
              管理研究档案与手动扫描
            </a>
          </div>
          {dossiers.coverageLabel ? (
            <p className="dossier-body">数据覆盖：{dossiers.coverageLabel}</p>
          ) : (
            <StatusBanner tone="warning">
              当前未提供完整数据覆盖，不能把没有信号解释为没有机会或风险。
            </StatusBanner>
          )}
          {dossiers.missingLabels?.length ? (
            <StatusBanner tone="warning">
              信号覆盖缺口：{dossiers.missingLabels.join('、')}
            </StatusBanner>
          ) : null}
          {(dossiers.signals || []).length ? (
            (dossiers.signals || []).map((sig) => {
              const targetHref = `#/frameworks/entities/${encodeURIComponent(sig.dossierId)}`;
              return (
                <article key={sig.id} className="dossier-record">
                  <header>
                    <h2>{sig.title}</h2>
                    <div className="button-row">
                      <Badge>{sig.kind}</Badge>
                      <Badge tone={sig.state === 'supported' ? 'success' : 'neutral'}>
                        {DOSSIER_STATE_LABELS[sig.state] || sig.state}
                      </Badge>
                    </div>
                  </header>
                  {sig.body ? <p className="dossier-body">{sig.body}</p> : null}
                  <p className="small muted">
                    时点：{sig.asOf || '未知'} · 来源：{sig.source || '待核验'}
                  </p>
                  <a
                    className="rwb-button"
                    data-variant="secondary"
                    href={targetHref}
                    data-dossier-select={sig.dossierId}
                    onClick={(e) => {
                      if (props.onDossierAction) {
                        e.preventDefault();
                        props.onDossierAction('select', { dossierId: sig.dossierId });
                      }
                    }}
                  >
                    查看证据与原观点
                  </a>
                </article>
              );
            })
          ) : (
            <p className="dossier-empty">
              {props.loading ? '正在读取信号…' : '当前筛选下没有已记录信号。'}
            </p>
          )}
        </>
      ) : (
        <div className="dossier-layout">
          <aside className="dossier-list" aria-label="长期研究档案">
            <h2>研究档案</h2>
            <Button
              variant="secondary"
              size="sm"
              data-dossier-create=""
              data-dossier-action="form"
              disabled={Boolean(props.busy)}
              onClick={() => props.onDossierAction?.('form', { form: 'create' })}
            >
              新建档案
            </Button>
            <label className="dossier-archived">
              <input
                type="checkbox"
                data-dossier-filter="includeArchived"
                checked={dossiers.includeArchived}
                onChange={(e) =>
                  props.onDossierFilterChange?.('includeArchived', e.currentTarget.checked)
                }
              />
              包含已归档
            </label>
            {dossiers.items.length ? (
              dossiers.items.map((item) => {
                const href = `#/frameworks/entities/${encodeURIComponent(item.id)}`;
                const active = item.id === dossiers.selectedId;
                return (
                  <a
                    key={item.id}
                    href={href}
                    className={`dossier-list-item ${active ? 'active' : ''}`}
                    aria-current={active ? 'page' : undefined}
                    data-dossier-select={item.id}
                    onClick={(e) => {
                      if (props.onDossierAction) {
                        e.preventDefault();
                        props.onDossierAction('select', { dossierId: item.id });
                      }
                    }}
                  >
                    <strong>{item.title}</strong>
                    <span>
                      {item.subject?.label || ''} · v{item.revision || 1}
                      {item.archived ? ' · 已归档' : ''}
                    </span>
                  </a>
                );
              })
            ) : (
              <p className="dossier-empty">尚无研究档案，先创建研究对象。</p>
            )}
            {dossiers.nextCursor ? (
              <Button
                size="sm"
                variant="secondary"
                data-dossier-action="more"
                disabled={Boolean(props.loading)}
                onClick={() => props.onDossierAction?.('more')}
              >
                加载更多档案
              </Button>
            ) : null}
          </aside>

          <div className="dossier-detail" role="region" aria-label="档案详情">
            {dossiers.activeForm === 'create' ? renderForm() : null}
            {!detail && dossiers.activeForm !== 'create' ? (
              <p className="dossier-empty">
                {dossiers.detailLoading
                  ? '正在读取档案与历史版本…'
                  : '选择一份档案，查看跨会话积累的判断与证据。'}
              </p>
            ) : null}
            {detail ? (
              <>
                <header className="dossier-detail-heading">
                  <div>
                    <span className="eyebrow">
                      {detail.subject?.label || ''} · {detail.subject?.key || ''}
                    </span>
                    <h1>{detail.title}</h1>
                    <p className="muted small">
                      档案版本 {detail.revision} · {detail.updatedAt || '更新时间未知'}
                      {detail.archived ? ' · 已归档' : ''}
                    </p>
                  </div>
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={Boolean(props.busy)}
                    onClick={() => props.onDossierAction?.('archive')}
                  >
                    {detail.archived ? '恢复档案' : '归档'}
                  </Button>
                </header>

                <div className="button-row">
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={busy}
                    onClick={() => props.onDossierAction?.('form', { form: 'record' })}
                  >
                    新增研究记录
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={busy}
                    onClick={() => props.onDossierAction?.('form', { form: 'evidence' })}
                  >
                    归入证据
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={busy}
                    onClick={() => props.onDossierAction?.('form', { form: 'link' })}
                  >
                    关联成果
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={busy}
                    onClick={() => props.onDossierAction?.('scan')}
                  >
                    手动扫描
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={
                      busy ||
                      (detail.tracking?.eligible !== true && detail.tracking?.enabled !== true)
                    }
                    onClick={() => props.onDossierAction?.('tracking')}
                  >
                    {detail.tracking?.enabled === true ? '关闭持续跟踪' : '开启持续跟踪'}
                  </Button>
                </div>

                {dossiers.scanCoverageLabel ? (
                  <p className="small muted">扫描覆盖：{dossiers.scanCoverageLabel}</p>
                ) : null}
                {dossiers.scanMissingLabels?.length ? (
                  <StatusBanner tone="warning">
                    扫描覆盖缺口：{dossiers.scanMissingLabels.join('、')}
                  </StatusBanner>
                ) : null}

                {dossiers.activeForm !== 'create' ? renderForm() : null}

                <nav className="dossier-anchor-nav" aria-label="档案内容">
                  {[
                    ['current', '当前判断'],
                    ['timeline', '观点时间线'],
                    ['evidence', '证据'],
                    ['risks', '催化剂与风险'],
                    ['results', '研究成果'],
                  ].map(([secId, label]) => (
                    <Button
                      key={secId}
                      size="sm"
                      variant="ghost"
                      data-dossier-tab={secId}
                      onClick={() => jumpToSection(secId)}
                    >
                      {label}
                    </Button>
                  ))}
                </nav>

                <section className="dossier-section" id="dossier-current">
                  <h2>当前判断</h2>
                  {detail.records
                    .filter((r) => ['opinion', 'note'].includes(r.kind))
                    .map((rec) => (
                      <article key={rec.id} className="dossier-record">
                        <header>
                          <h3>{rec.title}</h3>
                          <Badge>{DOSSIER_STATE_LABELS[rec.state] || rec.state}</Badge>
                        </header>
                        <p className="dossier-body">{rec.body}</p>
                        <Button
                          size="sm"
                          variant="ghost"
                          disabled={busy}
                          onClick={() =>
                            props.onDossierAction?.('revise', { recordId: rec.id })
                          }
                        >
                          修订记录
                        </Button>
                      </article>
                    ))}
                </section>

                <section className="dossier-section" id="dossier-timeline">
                  <h2>观点时间线</h2>
                  {(dossiers.timeline || []).map((t, idx) => (
                    <article key={idx} className="dossier-timeline-item">
                      <p className="muted small">
                        {t.createdAt || ''} · 版本 {t.revision ?? ''}
                      </p>
                      <strong>{t.title}</strong>
                      {t.body || t.reason ? <p className="dossier-body">{t.body || t.reason}</p> : null}
                    </article>
                  ))}
                  {dossiers.timelineCursor ? (
                    <Button
                      size="sm"
                      variant="secondary"
                      data-dossier-action="timeline-more"
                      disabled={Boolean(props.loading)}
                      onClick={() => props.onDossierAction?.('timeline-more')}
                    >
                      加载更早版本
                    </Button>
                  ) : null}
                </section>

                <section className="dossier-section" id="dossier-evidence">
                  <h2>证据</h2>
                  {detail.evidence.map((ev) => (
                    <article key={ev.id} className="dossier-evidence">
                      <strong>{ev.title}</strong>
                      <p className="small">
                        来源：{ev.source || '待核验'} · 公开时间：{ev.publishedAt || '未知'}
                      </p>
                      {ev.sha256 ? <p className="small mono">{ev.sha256}</p> : null}
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={Boolean(props.busy)}
                        onClick={() =>
                          props.onDossierAction?.('evidence', { evidenceId: ev.id })
                        }
                      >
                        重新鉴权并读取
                      </Button>
                    </article>
                  ))}
                </section>

                <section className="dossier-section" id="dossier-risks">
                  <h2>催化剂与风险</h2>
                  {detail.records
                    .filter((r) => ['catalyst', 'risk', 'signal'].includes(r.kind))
                    .map((rec) => (
                      <article key={rec.id} className="dossier-record">
                        <header>
                          <h3>{rec.title}</h3>
                          <Badge>{DOSSIER_KIND_LABELS[rec.kind] || rec.kind}</Badge>
                        </header>
                        <p className="dossier-body">{rec.body}</p>
                        <Button
                          size="sm"
                          variant="ghost"
                          data-dossier-action="revise"
                          disabled={busy}
                          onClick={() =>
                            props.onDossierAction?.('revise', { recordId: rec.id })
                          }
                        >
                          {rec.kind === 'signal' ? '核验／处置信号' : '修订记录'}
                        </Button>
                      </article>
                    ))}
                </section>

                <section className="dossier-section" id="dossier-results">
                  <h2>研究成果</h2>
                  {detail.links.map((lk) => {
                    const sessionHref = sanitizeHref(lk.sessionHref);
                    return (
                      <article key={lk.id} className="dossier-result">
                        <strong>{lk.title}</strong>
                        <p className="small">
                          {lk.type || ''} · 质量状态：{lk.quality || '未核验'}
                        </p>
                        <div className="button-row">
                          <Button
                            size="sm"
                            variant="secondary"
                            disabled={lk.state !== 'available' || Boolean(props.busy)}
                            onClick={() =>
                              props.onDossierAction?.('link-preview', { linkId: lk.id })
                            }
                          >
                            受控原件预览
                          </Button>
                          {lk.state === 'available' && sessionHref ? (
                            <a className="rwb-button" data-variant="ghost" href={sessionHref}>
                              查看来源会话
                            </a>
                          ) : null}
                        </div>
                      </article>
                    );
                  })}
                </section>

                <section className="dossier-section">
                  <h2>继续研究</h2>
                  <label>
                    研究方法
                    <Select
                      name="action"
                      value={handoffMethod}
                      onChange={(e) => {
                        setHandoffMethod(e.currentTarget.value);
                        props.onDossierFilterChange?.('handoffAction', e.currentTarget.value);
                      }}
                    >
                      {DOSSIER_METHOD_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </Select>
                  </label>
                  <div className="button-row">
                    <Button
                      size="sm"
                      variant="primary"
                      data-dossier-handoff="harness"
                      disabled={busy}
                      onClick={() =>
                        props.onDossierAction?.('handoff', {
                          mode: 'fingpt',
                          action: handoffMethod,
                        })
                      }
                    >
                      带入 Harness Agent
                    </Button>
                  </div>
                </section>
              </>
            ) : null}
          </div>
        </div>
      )}

      {dossiers.preview || dossiers.previewError ? (
        <aside className="dossier-preview" aria-label="证据读取结果">
          <div className="section-heading">
            <h2>原始证据预览</h2>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => props.onDossierAction?.('close-preview')}
            >
              关闭证据
            </Button>
          </div>
          {dossiers.previewError ? (
            <StatusBanner tone="danger">{dossiers.previewError}</StatusBanner>
          ) : dossiers.preview?.content ? (
            <pre>{dossiers.preview.content}</pre>
          ) : (
            <p className="muted">当前材料无可展示文本正文。</p>
          )}
        </aside>
      ) : null}
    </div>
  );
}

function AihotWorkspaceView({ props }: { props: IntelWorkspaceProps }) {
  const aihot = props.aihot;
  const pageRef = useRef<HTMLElement>(null);
  const [outlineOpen, setOutlineOpen] = useState(Boolean(aihot?.outlineOpen));
  const [newsSourceForm, setNewsSourceForm] = useState({
    id: '',
    name: '',
    kind: 'rss',
    tier: 'T2',
    interval: '30',
    mode: 'editorial',
    config: '{\n  "feedUrl": ""\n}',
    fulltext: false,
    enabled: true,
    reason: '',
    editing: false,
  });
  const [newsReceiptForm, setNewsReceiptForm] = useState({
    id: '',
    billed: 'false',
    note: '',
  });
  const [newsRequeueForm, setNewsRequeueForm] = useState({
    group: '',
    reason: '',
  });
  const [newsBudgetForm, setNewsBudgetForm] = useState({
    service: '',
    minute: '0',
    hour: '0',
    day: '0',
    reason: '',
  });
  const [newsModelForm, setNewsModelForm] = useState({
    capability: '',
    model: '',
    reason: '',
  });

  useEffect(() => {
    setOutlineOpen(Boolean(aihot?.outlineOpen));
  }, [aihot?.outlineOpen]);

  const mgmtSelection = aihot?.management?.selection || null;
  useEffect(() => {
    if (!mgmtSelection) return;
    const rawCfg =
      mgmtSelection.configText ??
      (mgmtSelection.config ? JSON.stringify(mgmtSelection.config, null, 2) : '{\n  "feedUrl": ""\n}');
    setNewsSourceForm({
      id: String(mgmtSelection.id || ''),
      name: String(mgmtSelection.name || ''),
      kind: String(mgmtSelection.kind || 'rss'),
      tier: String(mgmtSelection.tier || 'T2'),
      interval: String(mgmtSelection.interval_minutes ?? 30),
      mode: String(mgmtSelection.participation_mode || 'editorial'),
      config: typeof rawCfg === 'string' ? rawCfg : JSON.stringify(rawCfg, null, 2),
      fulltext: Boolean(mgmtSelection.site_fulltext),
      enabled: Boolean(mgmtSelection.enabled),
      reason: String(mgmtSelection.reason || ''),
      editing: Boolean(mgmtSelection.id),
    });
  }, [mgmtSelection]);

  useEffect(() => {
    const closeOpenFaces = () => {
      if (!pageRef.current) return;
      pageRef.current
        .querySelectorAll<HTMLDetailsElement>('.aihot-faces[open]')
        .forEach((el) => {
          el.open = false;
        });
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        closeOpenFaces();
      }
    };
    const onOutsidePointer = (event: Event) => {
      if (!pageRef.current) return;
      const target = event.target;
      pageRef.current
        .querySelectorAll<HTMLDetailsElement>('.aihot-faces[open]')
        .forEach((el) => {
          if (!(target instanceof Node) || !el.contains(target)) {
            el.open = false;
          }
        });
    };
    document.addEventListener('keydown', onKeyDown);
    document.addEventListener('pointerdown', onOutsidePointer);
    document.addEventListener('click', onOutsidePointer);
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      document.removeEventListener('pointerdown', onOutsidePointer);
      document.removeEventListener('click', onOutsidePointer);
    };
  }, []);

  if (!aihot) return null;

  const isReadingDetail = ['item', 'story', 'topic'].includes(aihot.tab);
  const isHot = aihot.tab === 'hot';
  const isArchive = aihot.tab === 'archive';
  const outlinePages = aihot.report?.pages || [];
  const hotEntries = (aihot.hotEntries || []) as ExtendedAihotHotEntry[];

  if (aihot.tab === 'manage') {
    const mgmt = aihot.management;
    const rows = Array.isArray((mgmt?.data as { rows?: unknown[] } | null)?.rows)
      ? ((mgmt?.data as { rows: Array<Record<string, unknown>> }).rows)
      : [];
    const tableCols: DataTableColumn[] = [
      { key: 'name', label: '信源' },
      { key: 'kind', label: '类型' },
      { key: 'health', label: '状态' },
      { key: 'items_7d', label: '近7日', align: 'right' },
    ];
    const tableRows: DataTableRow[] = rows.map((r, idx) => ({
      id: String(r.id || `src-${idx}`),
      cells: {
        name: String(r.name || ''),
        kind: String(r.kind || ''),
        health: `${String(r.health || 'unknown')} · ${r.enabled ? '启用' : '暂停'}`,
        items_7d: String(r.items_7d ?? '—'),
      },
    }));

    return (
      <section
        ref={pageRef}
        className="aihot-page ai-news-manage"
        data-aihot-page="manage"
        data-ai-news-manage="true"
        aria-busy={Boolean(props.loading)}
      >
        <nav className="aihot-module-bar" aria-label="AI 资讯管理">
          <a href="#/aihot/daily" data-aihot-tab="daily">
            ← 阅读资讯
          </a>
          <strong>自主采编管理</strong>
          <Button
            size="sm"
            variant="ghost"
            disabled={Boolean(props.loading)}
            onClick={() => props.onAihotAction?.('refresh')}
          >
            刷新
          </Button>
        </nav>

        {props.error ? <StatusBanner tone="danger">{props.error}</StatusBanner> : null}
        {props.message ? <StatusBanner tone="info">{props.message}</StatusBanner> : null}

        {mgmt?.accessDenied ? (
          <StateView variant="error" title="采编管理">
            <p>仅管理员可以配置全局信源、模型与预算。你可以在本模块阅读已发布资讯。</p>
          </StateView>
        ) : (
          <>
            <nav className="aihot-reading-actions" aria-label="采编管理栏目">
              {AI_NEWS_SECTIONS.map((sec) => (
                <a
                  key={sec.id}
                  href={`#/aihot/manage?section=${sec.id}`}
                  aria-current={mgmt?.section === sec.id ? 'page' : undefined}
                >
                  {sec.label}
                </a>
              ))}
            </nav>
            <GlassCard title={AI_NEWS_SECTIONS.find((s) => s.id === mgmt?.section)?.label || '采编管理'}>
              <p>本机原版引擎 · {mgmt?.status || '正在检查'} · 模型验收 NOT_RUN</p>
              {mgmt?.section === 'sources' ? (
                <>
                  <DataTable columns={tableCols} rows={tableRows} emptyTitle="暂无信源记录" />
                  {rows.length ? (
                    <div className="ai-news-source-actions button-row">
                      {rows.map((r, idx) => {
                        const rowId = String(r.id || `src-${idx}`);
                        return (
                          <Button
                            key={rowId}
                            size="sm"
                            variant="secondary"
                            data-news-source={rowId}
                            onClick={() => {
                              const rawCfg =
                                r.configText ??
                                (r.config && typeof r.config === 'object'
                                  ? JSON.stringify(r.config, null, 2)
                                  : undefined);
                              setNewsSourceForm((prev) => ({
                                ...prev,
                                id: rowId,
                                name: String(r.name || ''),
                                kind: String(r.kind || 'rss'),
                                tier: String(r.tier || prev.tier || 'T2'),
                                interval: String(r.interval_minutes ?? prev.interval ?? '30'),
                                mode: String(r.participation_mode || prev.mode || 'editorial'),
                                config: typeof rawCfg === 'string' ? rawCfg : prev.config,
                                fulltext:
                                  r.site_fulltext !== undefined
                                    ? Boolean(r.site_fulltext)
                                    : prev.fulltext,
                                enabled: Boolean(r.enabled),
                                editing: true,
                              }));
                              props.onAihotAction?.('news-source', { id: rowId });
                            }}
                          >
                            编辑与记录 · {String(r.name || rowId)}
                          </Button>
                        );
                      })}
                    </div>
                  ) : null}
                  <form
                    data-news-form="source"
                    className="aihot-panel"
                    onSubmit={(e) => {
                      e.preventDefault();
                      const submitter = (e.nativeEvent as SubmitEvent).submitter as
                        | HTMLButtonElement
                        | undefined;
                      const operation = submitter?.value || 'save';
                      props.onAihotAction?.('news-submit', {
                        form: 'source',
                        operation,
                        id: newsSourceForm.id,
                        name: newsSourceForm.name,
                        kind: newsSourceForm.kind,
                        tier: newsSourceForm.tier,
                        interval: newsSourceForm.interval,
                        mode: newsSourceForm.mode,
                        config: newsSourceForm.config,
                        fulltext: newsSourceForm.fulltext ? 'on' : '',
                        enabled: newsSourceForm.enabled ? 'on' : '',
                        reason: newsSourceForm.reason,
                      });
                    }}
                  >
                    <h3>{newsSourceForm.editing ? '编辑信源' : '添加信源'}</h3>
                    <div className="ai-news-fields">
                      <label>
                        标识
                        <input
                          name="id"
                          required
                          pattern="[a-z0-9][a-z0-9-]{2,79}"
                          readOnly={newsSourceForm.editing}
                          value={newsSourceForm.id}
                          onChange={(e) =>
                            setNewsSourceForm({ ...newsSourceForm, id: e.currentTarget.value })
                          }
                        />
                      </label>
                      <label>
                        名称
                        <input
                          name="name"
                          required
                          maxLength={200}
                          value={newsSourceForm.name}
                          onChange={(e) =>
                            setNewsSourceForm({ ...newsSourceForm, name: e.currentTarget.value })
                          }
                        />
                      </label>
                      <label>
                        类型
                        <Select
                          name="kind"
                          disabled={newsSourceForm.editing}
                          value={newsSourceForm.kind}
                          onChange={(e) =>
                            setNewsSourceForm({ ...newsSourceForm, kind: e.currentTarget.value })
                          }
                        >
                          <option value="rss">RSS</option>
                          <option value="web_list">网页</option>
                          <option value="json_list">JSON</option>
                          <option value="x_search">X（待凭据与预算）</option>
                          <option value="mp_account">微信公众号（待凭据与预算）</option>
                          <option value="external">外部推送（待接入密钥）</option>
                        </Select>
                      </label>
                      <label>
                        等级
                        <Select
                          name="tier"
                          value={newsSourceForm.tier}
                          onChange={(e) =>
                            setNewsSourceForm({ ...newsSourceForm, tier: e.currentTarget.value })
                          }
                        >
                          <option value="T1">T1</option>
                          <option value="T1_5">T1_5</option>
                          <option value="T2">T2</option>
                          <option value="EXCLUDE_MP">EXCLUDE_MP</option>
                        </Select>
                      </label>
                      <label>
                        间隔（分钟）
                        <input
                          name="interval"
                          type="number"
                          min="1"
                          max="1440"
                          required
                          value={newsSourceForm.interval}
                          onChange={(e) =>
                            setNewsSourceForm({
                              ...newsSourceForm,
                              interval: e.currentTarget.value,
                            })
                          }
                        />
                      </label>
                      <label>
                        参与方式
                        <Select
                          name="mode"
                          value={newsSourceForm.mode}
                          onChange={(e) =>
                            setNewsSourceForm({ ...newsSourceForm, mode: e.currentTarget.value })
                          }
                        >
                          <option value="editorial">editorial</option>
                          <option value="hot_signal">hot_signal</option>
                          <option value="isolated">isolated</option>
                        </Select>
                      </label>
                    </div>
                    <label>
                      采集规则（原引擎 JSON；请勿填写秘密）
                      <textarea
                        name="config"
                        rows={6}
                        required
                        value={newsSourceForm.config}
                        onChange={(e) =>
                          setNewsSourceForm({ ...newsSourceForm, config: e.currentTarget.value })
                        }
                      />
                    </label>
                    <label>
                      <input
                        type="checkbox"
                        name="fulltext"
                        checked={newsSourceForm.fulltext}
                        onChange={(e) =>
                          setNewsSourceForm({
                            ...newsSourceForm,
                            fulltext: e.currentTarget.checked,
                          })
                        }
                      />{' '}
                      允许站内全文（须有来源许可）
                    </label>
                    {newsSourceForm.editing ? (
                      <>
                        <label>
                          <input
                            type="checkbox"
                            name="enabled"
                            checked={newsSourceForm.enabled}
                            onChange={(e) =>
                              setNewsSourceForm({
                                ...newsSourceForm,
                                enabled: e.currentTarget.checked,
                              })
                            }
                          />{' '}
                          启用信源（仍受全局采集授权门控制）
                        </label>
                        <label>
                          修改原因
                          <input
                            name="reason"
                            required
                            value={newsSourceForm.reason}
                            onChange={(e) =>
                              setNewsSourceForm({
                                ...newsSourceForm,
                                reason: e.currentTarget.value,
                              })
                            }
                          />
                        </label>
                      </>
                    ) : null}
                    <div className="aihot-reading-actions">
                      <Button type="submit" variant="primary" name="operation" value="save">
                        保存配置
                      </Button>
                      <Button type="submit" variant="secondary" name="operation" value="preview">
                        免费试抓
                      </Button>
                      {newsSourceForm.editing ? (
                        <Button
                          type="button"
                          variant="ghost"
                          data-news-new=""
                          onClick={() => {
                            setNewsSourceForm({
                              id: '',
                              name: '',
                              kind: 'rss',
                              tier: 'T2',
                              interval: '30',
                              mode: 'editorial',
                              config: '{\n  "feedUrl": ""\n}',
                              fulltext: false,
                              enabled: true,
                              reason: '',
                              editing: false,
                            });
                            props.onAihotAction?.('news-new');
                          }}
                        >
                          新建另一个信源
                        </Button>
                      ) : null}
                    </div>
                  </form>
                  {mgmt.sourceDetail ? (
                    <details className="aihot-panel" open>
                      <summary>采集运行、内容、统计与审计历史</summary>
                      <pre className="ai-news-json">
                        {JSON.stringify(mgmt.sourceDetail, null, 2)}
                      </pre>
                    </details>
                  ) : null}
                  {mgmt.preview ? (
                    <details className="aihot-panel" open>
                      <summary>本次免费试抓结果</summary>
                      <pre className="ai-news-json">
                        {JSON.stringify(mgmt.preview, null, 2)}
                      </pre>
                    </details>
                  ) : null}
                </>
              ) : (
                <>
                  <pre className="ai-news-json">{JSON.stringify(mgmt?.data || {}, null, 2)}</pre>
                  {mgmt?.section === 'runs' ? (
                    <>
                      <form
                        data-news-form="receipt"
                        className="aihot-panel"
                        onSubmit={(e) => {
                          e.preventDefault();
                          props.onAihotAction?.('news-submit', {
                            form: 'receipt',
                            ...newsReceiptForm,
                          });
                        }}
                      >
                        <h3>人工核账后释放未知回执</h3>
                        <label>
                          回执编号
                          <input
                            name="id"
                            type="number"
                            min="1"
                            required
                            value={newsReceiptForm.id}
                            onChange={(e) =>
                              setNewsReceiptForm({ ...newsReceiptForm, id: e.currentTarget.value })
                            }
                          />
                        </label>
                        <label>
                          账单结论
                          <Select
                            name="billed"
                            value={newsReceiptForm.billed}
                            onChange={(e) =>
                              setNewsReceiptForm({
                                ...newsReceiptForm,
                                billed: e.currentTarget.value,
                              })
                            }
                          >
                            <option value="true">已确认计费</option>
                            <option value="false">已确认未计费</option>
                          </Select>
                        </label>
                        <label>
                          核账依据
                          <textarea
                            name="note"
                            required
                            value={newsReceiptForm.note}
                            onChange={(e) =>
                              setNewsReceiptForm({
                                ...newsReceiptForm,
                                note: e.currentTarget.value,
                              })
                            }
                          />
                        </label>
                        <Button type="submit" variant="primary">
                          记录核账并释放
                        </Button>
                      </form>
                      <form
                        data-news-form="requeue"
                        className="aihot-panel"
                        onSubmit={(e) => {
                          e.preventDefault();
                          props.onAihotAction?.('news-submit', {
                            form: 'requeue',
                            ...newsRequeueForm,
                          });
                        }}
                      >
                        <h3>重排失败处理</h3>
                        <label>
                          失败分组（空白为近30天全部失败）
                          <input
                            name="group"
                            value={newsRequeueForm.group}
                            onChange={(e) =>
                              setNewsRequeueForm({
                                ...newsRequeueForm,
                                group: e.currentTarget.value,
                              })
                            }
                          />
                        </label>
                        <label>
                          恢复原因
                          <input
                            name="reason"
                            required
                            value={newsRequeueForm.reason}
                            onChange={(e) =>
                              setNewsRequeueForm({
                                ...newsRequeueForm,
                                reason: e.currentTarget.value,
                              })
                            }
                          />
                        </label>
                        <Button type="submit" variant="secondary">
                          按当前授权重排
                        </Button>
                      </form>
                    </>
                  ) : null}
                  {mgmt?.section === 'settings' ? (
                    <form
                      data-news-form="budget"
                      className="aihot-panel"
                      onSubmit={(e) => {
                        e.preventDefault();
                        props.onAihotAction?.('news-submit', {
                          form: 'budget',
                          ...newsBudgetForm,
                        });
                      }}
                    >
                      <h3>调整持久预算</h3>
                      <label>
                        服务标识
                        <input
                          name="service"
                          required
                          value={newsBudgetForm.service}
                          onChange={(e) =>
                            setNewsBudgetForm({ ...newsBudgetForm, service: e.currentTarget.value })
                          }
                        />
                      </label>
                      <label>
                        每分钟
                        <input
                          name="minute"
                          type="number"
                          min="0"
                          required
                          value={newsBudgetForm.minute}
                          onChange={(e) =>
                            setNewsBudgetForm({ ...newsBudgetForm, minute: e.currentTarget.value })
                          }
                        />
                      </label>
                      <label>
                        每小时
                        <input
                          name="hour"
                          type="number"
                          min="0"
                          required
                          value={newsBudgetForm.hour}
                          onChange={(e) =>
                            setNewsBudgetForm({ ...newsBudgetForm, hour: e.currentTarget.value })
                          }
                        />
                      </label>
                      <label>
                        每天
                        <input
                          name="day"
                          type="number"
                          min="0"
                          required
                          value={newsBudgetForm.day}
                          onChange={(e) =>
                            setNewsBudgetForm({ ...newsBudgetForm, day: e.currentTarget.value })
                          }
                        />
                      </label>
                      <label>
                        原因
                        <input
                          name="reason"
                          required
                          value={newsBudgetForm.reason}
                          onChange={(e) =>
                            setNewsBudgetForm({ ...newsBudgetForm, reason: e.currentTarget.value })
                          }
                        />
                      </label>
                      <Button type="submit" variant="primary">
                        保存预算
                      </Button>
                    </form>
                  ) : null}
                  {mgmt?.section === 'models' ? (
                    <form
                      data-news-form="model"
                      className="aihot-panel"
                      onSubmit={(e) => {
                        e.preventDefault();
                        props.onAihotAction?.('news-submit', {
                          form: 'model',
                          ...newsModelForm,
                        });
                      }}
                    >
                      <h3>任务模型映射</h3>
                      <label>
                        任务 capability
                        <input
                          name="capability"
                          required
                          value={newsModelForm.capability}
                          onChange={(e) =>
                            setNewsModelForm({
                              ...newsModelForm,
                              capability: e.currentTarget.value,
                            })
                          }
                        />
                      </label>
                      <label>
                        已注册模型标识（留空使用原默认）
                        <input
                          name="model"
                          value={newsModelForm.model}
                          onChange={(e) =>
                            setNewsModelForm({ ...newsModelForm, model: e.currentTarget.value })
                          }
                        />
                      </label>
                      <label>
                        原因
                        <input
                          name="reason"
                          required
                          value={newsModelForm.reason}
                          onChange={(e) =>
                            setNewsModelForm({ ...newsModelForm, reason: e.currentTarget.value })
                          }
                        />
                      </label>
                      <Button type="submit" variant="primary">
                        保存映射
                      </Button>
                    </form>
                  ) : null}
                </>
              )}
            </GlassCard>
          </>
        )}
      </section>
    );
  }

  return (
    <section
      ref={pageRef}
      className={`aihot-page ${isHot ? 'aihot-hot' : isReadingDetail ? 'aihot-full-reading' : 'aihot-reports'}`}
      data-aihot-page={aihot.tab}
      aria-busy={Boolean(props.loading)}
    >
      <div className="aihot-module-bar">
        <nav aria-label="AIHOT 栏目">
          <a
            href="#/aihot/daily"
            data-aihot-tab="daily"
            aria-current={aihot.tab === 'daily' ? 'page' : undefined}
          >
            日报
          </a>
          <a
            href="#/aihot/weekly"
            data-aihot-tab="weekly"
            aria-current={aihot.tab === 'weekly' ? 'page' : undefined}
          >
            周报
          </a>
          <a
            href="#/aihot/monthly"
            data-aihot-tab="monthly"
            aria-current={aihot.tab === 'monthly' ? 'page' : undefined}
          >
            月报
          </a>
          <a
            href="#/aihot/hot"
            data-aihot-tab="hot"
            aria-current={isHot ? 'page' : undefined}
          >
            热点榜
          </a>
          <a
            href="#/aihot/archive"
            data-aihot-tab="archive"
            aria-current={aihot.tab === 'archive' ? 'page' : undefined}
          >
            归档
          </a>
        </nav>
        <div className="button-row">
          {aihot.canManage ? (
            <a href="#/aihot/manage" data-aihot-tab="manage">
              采编管理
            </a>
          ) : null}
          <Button
            size="sm"
            variant="ghost"
            data-aihot-refresh=""
            disabled={Boolean(props.loading)}
            onClick={() => props.onAihotAction?.('refresh')}
          >
            刷新
          </Button>
        </div>
      </div>

      {props.error ? <StatusBanner tone="danger">{props.error}</StatusBanner> : null}
      {props.message ? <StatusBanner tone="info">{props.message}</StatusBanner> : null}

      {isReadingDetail && aihot.detail ? (
        <article className="aihot-detail">
          <header>
            <div className="aihot-detail-meta">
              <a href={sanitizeHref(aihot.backHash) || '#/aihot/daily'}>← 返回</a>
              {aihot.detail.meta ? <span>{aihot.detail.meta}</span> : null}
            </div>
            <h1>{aihot.detail.title}</h1>
            <div className="aihot-reading-actions">
              <Button
                size="sm"
                variant="secondary"
                data-aihot-brief={aihot.detail.id}
                onClick={() => props.onAihotAction?.('brief', { id: aihot.detail!.id })}
              >
                生成简报
              </Button>
              <Button
                size="sm"
                variant="primary"
                data-aihot-handoff={aihot.detail.id}
                onClick={() => props.onAihotAction?.('handoff', { id: aihot.detail!.id })}
              >
                交给研究会话
              </Button>
              {aihot.detail.kind === 'item' ? (
                <>
                  <Button
                    size="sm"
                    variant="ghost"
                    data-aihot-copy="link"
                    onClick={() => props.onAihotAction?.('copy', { kind: 'link' })}
                  >
                    复制链接
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    data-aihot-copy="markdown"
                    onClick={() => props.onAihotAction?.('copy', { kind: 'markdown' })}
                  >
                    复制 Markdown
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    data-aihot-download=""
                    onClick={() => props.onAihotAction?.('download')}
                  >
                    导出 Markdown
                  </Button>
                </>
              ) : null}
            </div>
            {aihot.detail.actionNotice ? (
              <p role="status" className="muted small">
                {aihot.detail.actionNotice}
              </p>
            ) : null}
          </header>

          {aihot.detail.markdown ? (
            <section className="aihot-panel">
              <SafeMarkdown content={aihot.detail.markdown} />
            </section>
          ) : null}

          {aihot.detail.kind === 'item' ? (
            <section className="aihot-panel">
              <h2>继续了解事件</h2>
              <Button
                size="sm"
                variant="secondary"
                data-aihot-group=""
                disabled={Boolean(aihot.detail.groupLoading)}
                onClick={() => props.onAihotAction?.('load-group')}
              >
                {aihot.detail.groupLoading ? '正在读取…' : '查看同一新闻的全部来源'}
              </Button>
              {aihot.detail.groupError ? (
                <p role="alert" className="small">
                  {aihot.detail.groupError}
                </p>
              ) : null}
              {aihot.detail.groupReports?.length ? (
                <div className="aihot-group-reports">
                  {aihot.detail.groupReports.map((rep, idx) => {
                    const repUrl = sanitizeHref(rep.url);
                    return (
                      <article key={`${rep.title}-${idx}`} className="aihot-reading-row">
                        {rep.source ? <div className="aihot-detail-meta">{rep.source}</div> : null}
                        <h3>
                          {repUrl ? (
                            <a href={repUrl} {...safeExternalProps(repUrl)}>
                              {rep.title}
                            </a>
                          ) : (
                            rep.title
                          )}
                        </h3>
                      </article>
                    );
                  })}
                </div>
              ) : null}
            </section>
          ) : null}

          {aihot.detail.kind === 'story' ? (
            <section className="aihot-panel" id="aihot-story-reports">
              <h2>报道时间线</h2>
              <div className="aihot-reading-actions" aria-label="报道筛选">
                {(
                  [
                    ['all', '全部报道'],
                    ['official', '官方一手'],
                    ['selected', '精选报道'],
                  ] as const
                ).map(([filterKey, label]) => {
                  const active = (aihot.filter || 'all') === filterKey;
                  return (
                    <Button
                      key={filterKey}
                      size="sm"
                      variant={active ? 'primary' : 'ghost'}
                      pressed={active}
                      data-aihot-filter={filterKey}
                      onClick={() =>
                        props.onAihotAction?.('story-view', { filter: filterKey })
                      }
                    >
                      {label}
                    </Button>
                  );
                })}
                <Button
                  size="sm"
                  variant="ghost"
                  data-aihot-order={(aihot.order || 'desc') === 'desc' ? 'asc' : 'desc'}
                  onClick={() =>
                    props.onAihotAction?.('story-view', {
                      order: (aihot.order || 'desc') === 'desc' ? 'asc' : 'desc',
                    })
                  }
                >
                  {(aihot.order || 'desc') === 'desc' ? '最新在前 ↓' : '最早在前 ↑'}
                </Button>
              </div>
              {aihot.detail.items?.length ? (
                aihot.detail.items.map((row) => {
                  const itemHref = sanitizeHref(row.href);
                  return (
                    <article key={row.id} className="aihot-reading-row" data-aihot-item={row.id}>
                      <h3>
                        {itemHref ? (
                          <a href={itemHref} {...safeExternalProps(itemHref)}>
                            {row.title}
                          </a>
                        ) : (
                          row.title
                        )}
                      </h3>
                      {row.summary ? <p>{row.summary}</p> : null}
                    </article>
                  );
                })
              ) : (
                <p>这个筛选下没有报道。</p>
              )}
            </section>
          ) : aihot.detail.items?.length ? (
            <section className="aihot-panel">
              <h2>关联报道</h2>
              {aihot.detail.items.map((row) => {
                const itemHref = sanitizeHref(row.href);
                return (
                  <article key={row.id} className="aihot-reading-row" data-aihot-item={row.id}>
                    <h3>
                      {itemHref ? (
                        <a href={itemHref} {...safeExternalProps(itemHref)}>
                          {row.title}
                        </a>
                      ) : (
                        row.title
                      )}
                    </h3>
                    {row.summary ? <p>{row.summary}</p> : null}
                  </article>
                );
              })}
            </section>
          ) : null}
        </article>
      ) : null}

      {isHot ? (
        <div className="aihot-hot-page">
          <header className="aihot-hot-header">
            <div>
              <span className="aihot-live">● 实时热度</span>
              <h1>AI 热点榜</h1>
              <p>AI 圈讨论最多的 {hotEntries.length || 10} 件事</p>
            </div>
            <div className="button-row">
              <Button
                size="sm"
                variant="secondary"
                data-aihot-brief="hot"
                onClick={() => props.onAihotAction?.('brief', { id: 'hot' })}
              >
                生成热点简报
              </Button>
              <Button
                size="sm"
                variant="primary"
                data-aihot-handoff="hot"
                onClick={() => props.onAihotAction?.('handoff', { id: 'hot' })}
              >
                交给研究会话
              </Button>
            </div>
          </header>

          {hotEntries.length ? (
            <ol className="aihot-hot-list">
              {hotEntries.map((entry) => {
                const href = sanitizeHref(entry.href);
                const people = entry.participants || [];
                const total = entry.participantCount ?? people.length;
                return (
                  <li key={entry.id} className="aihot-hot-row" data-aihot-item={entry.id}>
                    <b className={`aihot-rank rank-${entry.rank}`}>
                      {String(entry.rank ?? 0).padStart(2, '0')}
                    </b>
                    <div>
                      <h3>
                        {href ? (
                          <a href={href} className="aihot-story-link">
                            {entry.title}
                          </a>
                        ) : (
                          entry.title
                        )}
                      </h3>
                      {entry.summary ? <p className="aihot-hot-summary">{entry.summary}</p> : null}
                    </div>
                    <details className="aihot-faces">
                      <summary aria-label={`${total}位参与者，查看名单`}>
                        {people.slice(0, 5).map((p, idx) => (
                          <span key={idx} className="aihot-face">
                            <b>{p.name.slice(0, 1) || '·'}</b>
                          </span>
                        ))}
                        {total > 5 ? <span className="aihot-face-more">+{total - 5}</span> : null}
                      </summary>
                      <div className="aihot-participants" role="region" aria-label={`第${entry.rank}名参与者名单`}>
                        <h4>参与者名单</h4>
                        <ul>
                          {people.map((p, idx) => (
                            <li key={idx}>
                              <span>{p.name}</span>
                            </li>
                          ))}
                        </ul>
                      </div>
                    </details>
                    <div className="aihot-row-heat">
                      <strong>{entry.heat || '—'}</strong>
                    </div>
                  </li>
                );
              })}
            </ol>
          ) : (
            <StateView variant="empty" title="暂时没有热点" />
          )}
        </div>
      ) : null}

      {!isHot && !isReadingDetail ? (
        <div className="aihot-layout">
          <aside className="aihot-archive">
            <h2>往期</h2>
            <nav className="aihot-archive-scroll" aria-label="历史期次">
              {Object.entries(aihot.months || {}).map(([monthId, monthState]) => {
                const isMonthOpen = (aihot.openMonths || []).includes(monthId);
                return (
                  <details
                    key={monthId}
                    data-aihot-month={monthId}
                    open={isMonthOpen}
                    onToggle={(e) => {
                      const nextOpen = e.currentTarget.open;
                      if (nextOpen !== isMonthOpen) {
                        props.onAihotAction?.('toggle-month', {
                          month: monthId,
                          open: String(nextOpen),
                        });
                      }
                    }}
                  >
                    <summary>{monthId}</summary>
                    <ul>
                      {(monthState.items || []).map((ed) => (
                        <li key={ed.key}>
                          <a
                            href={`#/aihot/${aihot.kind}?date=${encodeURIComponent(ed.key)}`}
                            data-aihot-date={ed.key}
                            aria-current={ed.key === aihot.date ? 'date' : undefined}
                          >
                            {ed.title || ed.key}
                          </a>
                        </li>
                      ))}
                    </ul>
                    {monthState.loading ? (
                      <p role="status" className="small muted">
                        读取中…
                      </p>
                    ) : null}
                    {monthState.error ? (
                      <p role="alert" className="small">
                        {monthState.error}{' '}
                        <Button
                          size="sm"
                          variant="ghost"
                          data-aihot-month-retry={monthId}
                          onClick={() =>
                            props.onAihotAction?.('load-month', { month: monthId })
                          }
                        >
                          重试
                        </Button>
                      </p>
                    ) : null}
                  </details>
                );
              })}
            </nav>
          </aside>

          <div className="aihot-reading">
            {!isArchive ? (
              <div className="aihot-phone-bar">
                <Button
                  size="sm"
                  variant="secondary"
                  data-aihot-outline=""
                  onClick={() => setOutlineOpen(true)}
                >
                  ☷ 本期目录
                </Button>
              </div>
            ) : null}
            <nav className="aihot-recent" aria-label="最近期次">
              {(aihot.recentEditions || []).map((ed) => (
                <a
                  key={ed.key}
                  href={sanitizeHref(ed.href) || '#'}
                  data-aihot-date={ed.key}
                  aria-current={ed.active ? 'date' : undefined}
                >
                  {ed.label}
                </a>
              ))}
            </nav>

            {isArchive ? (
              <article className="aihot-paper aihot-archive-book">
                <div className="aihot-dateline">
                  <span>AIHOT · AI {aihot.kind === 'weekly' ? '周报' : aihot.kind === 'monthly' ? '月报' : '日报'}</span>
                  <span>共 {(aihot.editions || []).length} 期</span>
                </div>
                <h1>往期归档合订本</h1>
                {Object.keys(aihot.months || {}).length ? (
                  Object.entries(aihot.months || {}).map(([monthId, monthState]) => (
                    <section key={monthId} className="aihot-section" data-aihot-month={monthId}>
                      <h2>{monthId}</h2>
                      {monthState.loading ? (
                        <p role="status" className="small muted">
                          读取中…
                        </p>
                      ) : null}
                      {monthState.error ? (
                        <p role="alert" className="small">
                          {monthState.error}{' '}
                          <Button
                            size="sm"
                            variant="ghost"
                            data-aihot-month-retry={monthId}
                            onClick={() =>
                              props.onAihotAction?.('load-month', { month: monthId })
                            }
                          >
                            重试
                          </Button>
                        </p>
                      ) : null}
                      <ul className="aihot-book-grid">
                        {(monthState.items || []).map((ed) => (
                          <li key={ed.key}>
                            <a
                              href={`#/aihot/${aihot.kind}?date=${encodeURIComponent(ed.key)}`}
                              data-aihot-date={ed.key}
                              aria-current={ed.key === aihot.date ? 'date' : undefined}
                            >
                              <span className="aihot-day-mark">
                                <b>{ed.key}</b>
                              </span>
                              <span>{ed.title || ed.key}</span>
                            </a>
                          </li>
                        ))}
                      </ul>
                    </section>
                  ))
                ) : (aihot.editions || []).length ? (
                  <section className="aihot-section">
                    <h2>全部已发布期次</h2>
                    <ul className="aihot-book-grid">
                      {(aihot.editions || []).map((ed) => (
                        <li key={ed.key}>
                          <a
                            href={`#/aihot/${aihot.kind}?date=${encodeURIComponent(ed.key)}`}
                            data-aihot-date={ed.key}
                            aria-current={ed.key === aihot.date ? 'date' : undefined}
                          >
                            <span className="aihot-day-mark">
                              <b>{ed.key}</b>
                            </span>
                            <span>{ed.title || ed.key}</span>
                          </a>
                        </li>
                      ))}
                    </ul>
                  </section>
                ) : (
                  <StateView variant="empty" title="暂无往期归档" />
                )}
              </article>
            ) : aihot.report ? (
              <article className="aihot-paper">
                <header className="aihot-masthead">
                  <div className="aihot-dateline">
                    <span>{aihot.report.key}</span>
                    <div className="button-row">
                      <Button
                        size="sm"
                        variant="secondary"
                        data-aihot-brief={aihot.report.key}
                        onClick={() =>
                          props.onAihotAction?.('brief', { id: aihot.report!.key })
                        }
                      >
                        生成期报简报
                      </Button>
                      <Button
                        size="sm"
                        variant="primary"
                        data-aihot-handoff={aihot.report.key}
                        onClick={() =>
                          props.onAihotAction?.('handoff', { id: aihot.report!.key })
                        }
                      >
                        交给研究会话
                      </Button>
                    </div>
                  </div>
                  <h1 id="aihot-report-start">{aihot.report.title}</h1>
                  {aihot.report.summary ? <p>{aihot.report.summary}</p> : null}
                </header>

                {outlinePages.map((page, pIdx) => (
                  <section key={page.id} id={page.id} className="aihot-section">
                    <div className="aihot-section-title">
                      <b>{String(pIdx + 1).padStart(2, '0')}</b>
                      <h2>{page.label}</h2>
                    </div>
                    <div className="aihot-story-grid">
                      {page.items.map((item) => {
                        const safeItemHref = sanitizeHref(item.href);
                        return (
                          <article key={item.id} className="aihot-story" data-aihot-item={item.id}>
                            <div className="aihot-story-meta">
                              <span>{item.source || 'AIHOT'}</span>
                            </div>
                            <h3>
                              {safeItemHref ? (
                                <a href={safeItemHref} {...safeExternalProps(safeItemHref)}>
                                  {item.title}
                                </a>
                              ) : (
                                item.title
                              )}
                            </h3>
                            {item.summary ? <p>{item.summary}</p> : null}
                          </article>
                        );
                      })}
                    </div>
                  </section>
                ))}

                {aihot.report.flashes?.length ? (
                  <section className="aihot-section" id="aihot-s-flash">
                    <div className="aihot-section-title">
                      <b>{String(outlinePages.length + 1).padStart(2, '0')}</b>
                      <h2>快讯</h2>
                    </div>
                    <ul className="aihot-flashes">
                      {aihot.report.flashes.map((fl) => (
                        <li key={fl.id} data-aihot-item={fl.id}>
                          <strong>{fl.title}</strong>
                          {fl.summary ? <p>{fl.summary}</p> : null}
                        </li>
                      ))}
                    </ul>
                  </section>
                ) : null}
              </article>
            ) : (
              <StateView
                variant={props.loading ? 'loading' : 'empty'}
                title={props.loading ? '正在读取 AIHOT…' : '当前暂无可用期报'}
              />
            )}
          </div>
        </div>
      ) : null}

      <GlassModal
        title="本期目录"
        open={outlineOpen}
        onClose={() => setOutlineOpen(false)}
        className="aihot-outline-dialog"
      >
        <div className="aihot-outline-list">
          <button
            type="button"
            className="aihot-jump"
            onClick={() => {
              setOutlineOpen(false);
              document.getElementById('aihot-report-start')?.scrollIntoView({ behavior: 'smooth' });
            }}
          >
            头版
          </button>
          {outlinePages.map((p, idx) => (
            <button
              key={p.id}
              type="button"
              className="aihot-jump"
              onClick={() => {
                setOutlineOpen(false);
                document.getElementById(p.id)?.scrollIntoView({ behavior: 'smooth' });
              }}
            >
              {String(idx + 1).padStart(2, '0')} {p.label}
            </button>
          ))}
        </div>
      </GlassModal>

      <footer className="aihot-footer">
        <span>本机自主资讯库</span>
        <span>时间按北京时间显示 · 从自主材料重新起刊</span>
      </footer>
    </section>
  );
}

export { IntelFeedView, HotWorkspaceView, DossierWorkspaceView, AihotWorkspaceView };
