import React, { useEffect, useId, useMemo, useRef, useState } from 'react';
import {
  Badge,
  Button,
  Field,
  GlassCard,
  GlassModal,
  GlassSurface,
  Select,
  StateView,
  StatusBanner,
  type Tone,
} from './components';
import { EventLabSection } from './EventLabSection';
import { ShellIcon } from './icons';
import { DataTable, SafeMarkdown, sanitizeHref, type DataTableColumn, type DataTableRow } from './workspace-utils';
import type {
  DiscoveryMaterialItem,
  DiscoveryThemeItem,
  DossierDetailModel,
  HotEventCardModel,
  HotEventDetailModel,
  IntelDetailDrawerModel,
  IntelEventItem,
  IntelWorkspaceProps,
  WorkspaceNoticeTone,
} from './workspace-types';
import './styles/phase3-intel.css';

const FOCUSABLE_SELECTOR = [
  'a[href]',
  'button:not(:disabled)',
  'input:not(:disabled)',
  'select:not(:disabled)',
  'textarea:not(:disabled)',
  '[tabindex]:not([tabindex="-1"])',
].join(', ');

function toTone(tone: WorkspaceNoticeTone): Tone {
  return tone === 'error' ? 'danger' : tone;
}

function safeExternalProps(href: string | undefined) {
  if (!href || !/^https?:/i.test(href)) return {};
  return { target: '_blank', rel: 'noopener noreferrer' };
}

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

const DISCOVERY_HORIZONS: Array<{ id: 'short' | 'medium' | 'long'; label: string; span: string }> = [
  { id: 'short', label: '短期', span: '近期变化' },
  { id: 'medium', label: '中期', span: '逻辑验证' },
  { id: 'long', label: '长期', span: '结构变化' },
];

const DISCOVERY_TABS: Array<{ id: 'evidence' | 'counter' | 'conditions' | 'history'; label: string }> = [
  { id: 'evidence', label: '证据现场' },
  { id: 'counter', label: '反方与边界' },
  { id: 'conditions', label: '跟踪条件' },
  { id: 'history', label: '判断履历' },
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

function IntelNavStrip({
  tabs,
  dataTabAttr = false,
}: {
  tabs?: Array<{ id: string; label: string; href: string; active?: boolean }>;
  dataTabAttr?: boolean;
}) {
  if (!tabs?.length) return null;
  return (
    <nav className="intel-tabs" aria-label="研究情报栏目">
      {tabs.map((tab) => {
        const safeHref = sanitizeHref(tab.href) || '#';
        return (
          <a
            key={tab.id}
            href={safeHref}
            className={tab.active ? 'active' : undefined}
            aria-current={tab.active ? 'page' : undefined}
            data-intel-tab={dataTabAttr ? tab.id : undefined}
          >
            {tab.label}
          </a>
        );
      })}
    </nav>
  );
}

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
          <p className="intel-loading" role="status">
            正在读取详情与原文依据…
          </p>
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
      <header className="intel-page-header">
        <div>
          <span className="eyebrow">RESEARCH INTELLIGENCE</span>
          <h1>{props.title || '研究情报'}</h1>
          <p className="muted">{props.subtitle || '跨来源阅读资讯，追踪事件变化与原文证据。'}</p>
        </div>
        {intel.tab !== 'events' ? (
          <div className="button-row">
            <Button
              variant="secondary"
              data-intel-refresh=""
              data-intel-action="refresh"
              disabled={Boolean(props.loading)}
              onClick={() => (props.onIntelAction ? props.onIntelAction('refresh') : props.onRefresh?.())}
            >
              <ShellIcon name="restore" />
              {props.loading ? '读取中…' : '刷新资讯'}
            </Button>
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
            <p className="intel-loading" role="status">
              正在读取资讯…
            </p>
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

function DiscoveryMaterialList({
  materials,
  selectedIds,
  disabled,
  onToggle,
  onOpenSource,
}: {
  materials: DiscoveryMaterialItem[];
  selectedIds?: string[];
  disabled?: boolean;
  onToggle?: (next: string[]) => void;
  onOpenSource?: (materialId: string) => void;
}) {
  return (
    <>
      {materials.map((item) => {
        const safeUrl = sanitizeHref(item.url);
        const isChecked = selectedIds ? selectedIds.includes(item.id) : false;
        return (
          <article key={item.id} className="d-evidence">
            <div className="d-source-label">
              {selectedIds ? (
                <input
                  type="checkbox"
                  name="material_ids"
                  data-discovery-field="material_ids"
                  value={item.id}
                  aria-label={`选择 ${item.title}`}
                  checked={isChecked}
                  disabled={disabled}
                  onChange={(e) => {
                    const checked = e.currentTarget.checked;
                    const next = checked
                      ? [...new Set([...selectedIds, item.id])]
                      : selectedIds.filter((id) => id !== item.id);
                    onToggle?.(next);
                  }}
                />
              ) : (
                <span>{item.label || '事件资料包'}</span>
              )}
              <span>{item.kind || '事件汇总'}</span>
            </div>
            <div>
              <strong>{item.title || '未命名资料'}</strong>
              <p>{item.note || '选材时将核对归档原件；此处是现有事件摘要。'}</p>
              <small>
                {item.publisher || '来源待核实'} · 发布 {item.publishedAt || '时间待核实'} · 采集{' '}
                {item.acquiredAt || '时间待核实'} · 版本{' '}
                {item.revision ?? '待核实'}
              </small>
              <details>
                <summary>完整资料身份与内容版本</summary>
                <p>{item.id || '未提供'}</p>
                <p>{item.contentSha256 || '内容哈希待核对'}</p>
              </details>
              {safeUrl ? (
                <a className="d-text-button" href={safeUrl} {...safeExternalProps(safeUrl)}>
                  打开来源入口 ↗
                </a>
              ) : null}
            </div>
            {!selectedIds && onOpenSource ? (
              <button
                type="button"
                className="d-text-button"
                data-discovery-open="source"
                data-discovery-action="source"
                data-id={item.id}
                onClick={() => onOpenSource(item.id)}
              >
                {item.revision == null ? '版本待核实' : `版本 ${item.revision}`}
              </button>
            ) : null}
          </article>
        );
      })}
    </>
  );
}

function DiscoveryWorkspaceView({ props }: { props: IntelWorkspaceProps }) {
  const discovery = props.discovery;
  const pageRef = useRef<HTMLDivElement>(null);
  const drawerRef = useRef<HTMLElement>(null);
  const tabButtonRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  const openerRef = useRef<HTMLElement | null>(null);
  const wasDrawerOpenRef = useRef(false);
  const onDiscoveryActionRef = useRef(props.onDiscoveryAction);
  onDiscoveryActionRef.current = props.onDiscoveryAction;

  const isDrawerOpen = Boolean(discovery?.drawer);

  useEffect(() => {
    const pageEl = pageRef.current;
    if (!isDrawerOpen) {
      if (wasDrawerOpenRef.current) {
        wasDrawerOpenRef.current = false;
        const prior = openerRef.current;
        openerRef.current = null;
        if (prior && prior.isConnected) {
          prior.focus({ preventScroll: true });
        }
      }
      return;
    }

    wasDrawerOpenRef.current = true;
    if (!openerRef.current && document.activeElement instanceof HTMLElement) {
      openerRef.current = document.activeElement;
    }

    const modifiedInert: HTMLElement[] = [];
    const setInert = (el: Element | null) => {
      if (!(el instanceof HTMLElement)) return;
      if (el.inert) return;
      el.inert = true;
      modifiedInert.push(el);
    };

    if (pageEl) {
      for (const child of Array.from(pageEl.children)) {
        if (!child.classList.contains('d-drawer-backdrop')) {
          setInert(child);
        }
      }
    }
    for (const chrome of Array.from(document.querySelectorAll('.navigation-column, .topbar'))) {
      setInert(chrome);
    }

    const drawerEl = drawerRef.current;
    const titleEl = document.getElementById('discovery-drawer-title');
    if (titleEl) {
      titleEl.focus({ preventScroll: true });
    } else if (drawerEl) {
      const firstFocusable = drawerEl.querySelector<HTMLElement>(FOCUSABLE_SELECTOR);
      firstFocusable?.focus({ preventScroll: true });
    }

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        onDiscoveryActionRef.current?.('close');
        return;
      }
      if (event.key === 'Tab' && drawerEl) {
        const focusables = Array.from(
          drawerEl.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR),
        ).filter((node) => !node.hasAttribute('disabled') && !node.closest('[hidden], [inert]'));
        if (!focusables.length) {
          event.preventDefault();
          drawerEl.focus({ preventScroll: true });
          return;
        }
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        const active = document.activeElement;
        if (event.shiftKey) {
          if (active === first || active === drawerEl || !drawerEl.contains(active)) {
            event.preventDefault();
            last.focus({ preventScroll: true });
          }
        } else if (active === last || !drawerEl.contains(active)) {
          event.preventDefault();
          first.focus({ preventScroll: true });
        }
      }
    };

    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      for (const el of modifiedInert) {
        el.inert = false;
      }
    };
  }, [isDrawerOpen]);

  if (!discovery) return null;

  const current: DiscoveryThemeItem | undefined =
    discovery.themes.find((t) => t.id === discovery.selectedId) || discovery.themes[0];
  const canAct = Boolean(current && current.actionable !== false && current.materials?.length);
  const rawNews = current?.sourceKind === 'news';
  const primaryMaterial = current?.materials?.[0];
  const primaryUrl = sanitizeHref(primaryMaterial?.url);

  const drawer = discovery.drawer;
  const rDraft = drawer?.researchDraft;
  const tDraft = drawer?.trackDraft;

  const openDrawer = (action: string, id?: string, trigger?: HTMLElement | null) => {
    if (trigger) openerRef.current = trigger;
    props.onDiscoveryAction?.(action, id);
  };

  return (
    <div ref={pageRef} className="intel-page discovery-page d-page">
      <header className="intel-page-header">
        <div>
          <p className="d-breadcrumb">研究情报 / 今日发现</p>
          <h1>今日发现</h1>
        </div>
        <Button
          id="discovery-refresh-button"
          variant="secondary"
          data-discovery-action="refresh"
          disabled={Boolean(props.loading)}
          onClick={() => (props.onDiscoveryAction ? props.onDiscoveryAction('refresh') : props.onRefresh?.())}
        >
          <ShellIcon name="restore" />
          {props.loading ? '读取中…' : '刷新资讯'}
        </Button>
      </header>

      <IntelNavStrip tabs={props.navTabs} />

      {props.error ? <StatusBanner tone="danger">{props.error}</StatusBanner> : null}

      <div className="d-toolbar">
        <div className="d-lane-switch" role="group" aria-label="资料类型" data-discovery-feed={discovery.feedView}>
          <button
            type="button"
            data-discovery-action="view"
            data-id="news"
            aria-pressed={discovery.feedView !== 'events'}
            onClick={() => props.onDiscoveryAction?.('view', 'news')}
          >
            最新资讯
          </button>
          <button
            type="button"
            data-discovery-action="view"
            data-id="events"
            aria-pressed={discovery.feedView === 'events'}
            onClick={() => props.onDiscoveryAction?.('view', 'events')}
          >
            事件与已有研判
          </button>
        </div>

        <div className="d-filters">
          <label className="d-query">
            <ShellIcon name="search" />
            <input
              id="discovery-query"
              type="search"
              data-discovery-query=""
              value={discovery.query}
              aria-label="筛选研究命题"
              placeholder="搜索标题或来源"
              onChange={(e) => props.onDiscoveryFilterChange?.('query', e.currentTarget.value)}
            />
          </label>

          <Select
            id="discovery-publisher"
            data-discovery-publisher=""
            aria-label="筛选来源"
            value={discovery.publisher}
            onChange={(e) => props.onDiscoveryFilterChange?.('publisher', e.currentTarget.value)}
          >
            <option value="">全部来源</option>
            {(discovery.publishers || []).map((pub) => (
              <option key={pub} value={pub}>
                {pub}
              </option>
            ))}
          </Select>

          <label>
            分类
            <Select
              id="discovery-filter-category"
              data-discovery-filter="category"
              value={discovery.filters.category || ''}
              onChange={(e) => props.onDiscoveryFilterChange?.('category', e.currentTarget.value)}
            >
              <option value="">全部</option>
              {(discovery.categories || []).map((cat) => (
                <option key={cat} value={cat}>
                  {cat}
                </option>
              ))}
            </Select>
          </label>

          <label>
            来源重要性
            <Select
              id="discovery-filter-importance"
              data-discovery-filter="importance"
              value={discovery.filters.importance || ''}
              onChange={(e) => props.onDiscoveryFilterChange?.('importance', e.currentTarget.value)}
            >
              <option value="">全部</option>
              {(discovery.importances || []).map((imp) => (
                <option key={imp} value={imp}>
                  {imp}
                </option>
              ))}
            </Select>
          </label>

          <label>
            起始
            <input
              id="discovery-filter-from"
              type="date"
              data-discovery-filter="from"
              value={discovery.filters.from || ''}
              onChange={(e) => props.onDiscoveryFilterChange?.('from', e.currentTarget.value)}
            />
          </label>

          <label>
            截止
            <input
              id="discovery-filter-to"
              type="date"
              data-discovery-filter="to"
              value={discovery.filters.to || ''}
              onChange={(e) => props.onDiscoveryFilterChange?.('to', e.currentTarget.value)}
            />
          </label>

          <label>
            自选关联
            <Select
              id="discovery-filter-watchlist"
              data-discovery-filter="watchlist"
              value={discovery.filters.watchlist || ''}
              onChange={(e) => props.onDiscoveryFilterChange?.('watchlist', e.currentTarget.value)}
            >
              <option value="">全部</option>
              {(discovery.watchlists || []).map((wl) => (
                <option key={wl.id} value={wl.id}>
                  {wl.name}
                </option>
              ))}
            </Select>
          </label>

          <div className="d-horizons" role="group" aria-label="研究期限">
            <span>研究期限</span>
            {DISCOVERY_HORIZONS.map((h) => (
              <button
                key={h.id}
                type="button"
                title={h.span}
                data-discovery-action="horizon"
                data-id={h.id}
                aria-pressed={discovery.horizon === h.id}
                onClick={() => props.onDiscoveryAction?.('horizon', h.id)}
              >
                <strong>{h.label}</strong>
              </button>
            ))}
          </div>
        </div>
      </div>

      {!current ? (
        <section className="d-empty" role="status">
          <ShellIcon name="search" />
          <h2>{discovery.emptyState?.title || '当前筛选没有匹配的资料'}</h2>
          <p>
            {discovery.emptyState?.code === 'association_unknown'
              ? '无法据此判断是否涉及自选。可取消自选筛选阅读原始资讯，不把缺关联解释为没有自选资讯。'
              : '仅筛选本次实际返回的有界资料集，可调整筛选或切换资料类型。'}
          </p>
        </section>
      ) : (
        <div className="d-workspace" data-discovery-feed={discovery.feedView}>
          <aside className="d-theme-column" aria-label="研究主题">
            <div className="d-column-title">
              <strong>按明确发布时间排序</strong>
              <span>{discovery.themes.length} 条</span>
            </div>
            <div className="d-theme-list">
              {discovery.themes.map((theme, idx) => {
                const selected = current.id === theme.id;
                return (
                  <button
                    key={theme.id}
                    type="button"
                    className={`d-theme ${selected ? 'selected' : ''}`}
                    data-discovery-action="theme"
                    data-id={theme.id}
                    aria-pressed={selected}
                    onClick={() => props.onDiscoveryAction?.('theme', theme.id)}
                  >
                    <span className="d-theme-number">{String(idx + 1).padStart(2, '0')}</span>
                    <span>
                      <small>
                        {theme.publisher || theme.category || '来源未报告'} ·{' '}
                        {theme.sourceKind === 'news' ? '未形成研判' : '事件记录'}
                      </small>
                      <strong>{theme.name || theme.title}</strong>
                      {theme.publishedAt ? (
                        <span className="d-theme-meta">{theme.publishedAt}</span>
                      ) : null}
                    </span>
                    <ShellIcon name="chevronRight" />
                  </button>
                );
              })}
            </div>
            <div className="d-list-foot">
              <p>仅筛选本次有界返回集；未知发布时间不进入日期筛选。</p>
            </div>
          </aside>

          <section className="d-focus" aria-label="当前研究命题">
            <div className="d-focus-body">
              <div className="d-hero-kicker">
                <span>{current.category || '来源未分类'}</span>
                <span className="d-chip">
                  {rawNews ? '原始资讯 · 未形成研判' : '来源归纳 · 非质量结论'}
                </span>
              </div>
              <h2>{current.title}</h2>
              <div className="d-source-line">
                <span>{current.publisher || primaryMaterial?.publisher || '来源未报告'}</span>
                <span>发布 {current.publishedAt || primaryMaterial?.publishedAt || '时间待核实'}</span>
                {primaryUrl ? (
                  <a href={primaryUrl} {...safeExternalProps(primaryUrl)}>
                    打开来源原文 ↗
                  </a>
                ) : null}
              </div>

              <section className="d-summary">
                <h3>{rawNews ? '来源摘要' : '来源现有记录'}</h3>
                <p>{current.description || '来源未提供摘要。'}</p>
                <p className="d-inline-note">
                  现有来源返回内容，尚未独立核验原文；不构成RWB研究结论。
                </p>
              </section>

              {rawNews ? (
                <section className="d-association-control">
                  <h3>已有研判</h3>
                  <div className="d-judgment-clock">研判截止：未关联或由关联事件分别报告</div>
                  <div className="d-filters">
                    <label>
                      核对已有事件的原始地址
                      <Select
                        id="discovery-association"
                        data-discovery-association=""
                        aria-label="选择关联事件"
                        value={discovery.associationEvent || ''}
                        disabled={Boolean(discovery.associationBusy || !canAct)}
                        onChange={(e) =>
                          props.onDiscoveryFilterChange?.('associationEvent', e.currentTarget.value)
                        }
                      >
                        <option value="">选择当前预览中的事件</option>
                        {discovery.themes
                          .filter((t) => t.sourceKind !== 'news')
                          .map((ev) => (
                            <option key={ev.id} value={ev.id}>
                              {ev.title.slice(0, 120)}
                            </option>
                          ))}
                      </Select>
                    </label>
                    <Button
                      id="discovery-associate-button"
                      variant="secondary"
                      data-discovery-action="associate"
                      disabled={!discovery.associationEvent || !canAct || Boolean(discovery.associationBusy)}
                      onClick={() => props.onDiscoveryAction?.('associate')}
                    >
                      {discovery.associationBusy ? '核对中…' : '核对来源地址关联'}
                    </Button>
                  </div>
                  {discovery.associationError ? (
                    <StatusBanner tone="warning">{discovery.associationError}</StatusBanner>
                  ) : null}
                </section>
              ) : null}

              <div className="d-detail-section">
                <div className="d-detail-tabs" role="tablist" aria-label="命题资料">
                  {DISCOVERY_TABS.map((t, idx) => {
                    const selected = discovery.activeTab === t.id;
                    return (
                      <button
                        key={t.id}
                        ref={(el) => {
                          tabButtonRefs.current[t.id] = el;
                        }}
                        type="button"
                        id={`discovery-tab-${t.id}`}
                        role="tab"
                        aria-selected={selected}
                        aria-controls={`discovery-panel-${t.id}`}
                        tabIndex={selected ? 0 : -1}
                        data-discovery-action="tab"
                        data-id={t.id}
                        onClick={() => props.onDiscoveryAction?.('tab', t.id)}
                        onKeyDown={(e) => {
                          let nextIdx = -1;
                          if (e.key === 'ArrowRight') nextIdx = (idx + 1) % DISCOVERY_TABS.length;
                          else if (e.key === 'ArrowLeft') {
                            nextIdx = (idx - 1 + DISCOVERY_TABS.length) % DISCOVERY_TABS.length;
                          } else if (e.key === 'Home') nextIdx = 0;
                          else if (e.key === 'End') nextIdx = DISCOVERY_TABS.length - 1;
                          if (nextIdx < 0) return;
                          e.preventDefault();
                          const nextTab = DISCOVERY_TABS[nextIdx];
                          tabButtonRefs.current[nextTab.id]?.focus({ preventScroll: true });
                          props.onDiscoveryAction?.('tab', nextTab.id);
                        }}
                      >
                        {t.label}
                      </button>
                    );
                  })}
                </div>

                <section
                  id={`discovery-panel-${discovery.activeTab}`}
                  role="tabpanel"
                  aria-labelledby={`discovery-tab-${discovery.activeTab}`}
                  className="d-detail-body"
                >
                  {discovery.activeTab === 'evidence' ? (
                    <>
                      {!rawNews ? (
                        <section className="d-event-context">
                          <h3>传导、标的与下一验证点</h3>
                          {current.assets?.length ? (
                            <p>关联资产 {current.assets.join(' · ')}</p>
                          ) : (
                            <p className="d-inline-note">关联资产尚未映射，保持缺口。</p>
                          )}
                          {current.chains?.length ? (
                            <div className="d-chain">
                              {current.chains.map((ch, cIdx) => (
                                <button
                                  key={cIdx}
                                  type="button"
                                  className={discovery.chainIndex === cIdx ? 'selected' : undefined}
                                  data-discovery-action="chain"
                                  data-index={cIdx}
                                  aria-pressed={discovery.chainIndex === cIdx}
                                  onClick={() => props.onDiscoveryAction?.('chain', String(cIdx))}
                                >
                                  <span>环节 {cIdx + 1}</span>
                                  <strong>{ch.title || '传导环节'}</strong>
                                  {ch.summary ? <small>{ch.summary}</small> : null}
                                </button>
                              ))}
                            </div>
                          ) : null}
                          <p>下一验证点：{current.next || '尚未提供具体进展，保持待核验。'}</p>
                        </section>
                      ) : null}
                      <div className="d-evidence-head">
                        <p>{rawNews ? '原始资讯与关联归档' : '现有事件归纳与报道线索'}</p>
                        <span>冻结时核对原件 · 版本分别保留</span>
                      </div>
                      <DiscoveryMaterialList
                        materials={current.materials || []}
                        onOpenSource={(mid) => openDrawer('source', mid)}
                      />
                    </>
                  ) : null}

                  {discovery.activeTab === 'counter' ? (
                    <div className="d-counter-grid">
                      <section>
                        <h3>先读反方证据</h3>
                        {current.counterPoints?.length ? (
                          current.counterPoints.map((val, i) => (
                            <div key={i} className="d-point">
                              <span>{i + 1}</span>
                              <p>{val}</p>
                            </div>
                          ))
                        ) : (
                          <p className="d-inline-note">
                            当前来源未提供反方证据，不能据此认定不存在反证。
                          </p>
                        )}
                      </section>
                      <section>
                        <h3>什么会让逻辑失效</h3>
                        {current.conditions?.length ? (
                          current.conditions.map((val, i) => (
                            <p key={i} className="d-condition">
                              {val}
                            </p>
                          ))
                        ) : (
                          <p className="d-inline-note">失效条件尚待研究核实。</p>
                        )}
                      </section>
                    </div>
                  ) : null}

                  {discovery.activeTab === 'conditions' ? (
                    <div className="d-follow-content">
                      <div>
                        <span className="d-mini-label">下一次，核查这些变化</span>
                        <h3>{current.next || '先核对原件、日期与覆盖范围。'}</h3>
                        <ul>
                          {(current.conditions || []).map((val, i) => (
                            <li key={i}>{val}</li>
                          ))}
                        </ul>
                      </div>
                      <aside>
                        <span className="d-mini-label">持续跟踪</span>
                        <p>按确认的日程复核证据。保存草稿不会启用日程。</p>
                        <Button
                          variant="secondary"
                          data-discovery-open="tracking"
                          data-discovery-action="tracking"
                          onClick={(e) => openDrawer('tracking', undefined, e.currentTarget)}
                        >
                          设置跟踪
                        </Button>
                        {discovery.tracksError ? <p>{discovery.tracksError}</p> : null}
                      </aside>
                    </div>
                  ) : null}

                  {discovery.activeTab === 'history' ? (
                    <div className="d-history">
                      <h3>每次判断留在当时的证据里</h3>
                      <p>
                        交接记录只证明准备或受理状态；实际研究正文、产物与质量结果保留在原研究会话。
                      </p>
                      {discovery.historyError ? (
                        <StatusBanner tone="warning">{discovery.historyError}</StatusBanner>
                      ) : null}
                      {discovery.handoffs?.length ? (
                        discovery.handoffs.map((row) => (
                          <div key={row.handoffId} className="d-draft-record">
                            <strong>{row.title}</strong>
                            <span>{row.state} · 质量未核对，请查看原研究会话</span>
                            <button
                              type="button"
                              className="d-text-button"
                              data-discovery-action="history-status"
                              data-id={row.handoffId}
                              onClick={(e) =>
                                openDrawer('history-status', row.handoffId, e.currentTarget)
                              }
                            >
                              核对原交接状态
                            </button>
                          </div>
                        ))
                      ) : (
                        <p className="d-inline-note">此页面尚无已准备的研究交接。</p>
                      )}
                    </div>
                  ) : null}
                </section>
              </div>
            </div>

            <footer className="d-focus-actions d-action-bar">
              <div>
                <strong>先核对来源，再手动研究</strong>
                <span>
                  研究期限{' '}
                  {DISCOVERY_HORIZONS.find((h) => h.id === discovery.horizon)?.label || '待确认'}
                </span>
              </div>
              <div>
                <Button
                  variant="secondary"
                  data-discovery-open="tracking"
                  data-discovery-action="tracking"
                  disabled={!canAct}
                  onClick={(e) => openDrawer('tracking', undefined, e.currentTarget)}
                >
                  设置跟踪
                </Button>
                <Button
                  variant="primary"
                  data-discovery-open="research"
                  data-discovery-action="research"
                  disabled={!canAct}
                  onClick={(e) => openDrawer('research', undefined, e.currentTarget)}
                >
                  手动研究 <ShellIcon name="arrowRight" />
                </Button>
              </div>
            </footer>
          </section>
        </div>
      )}

      <footer className="d-page-footer">
        <span>Golddata / Vibe-Research · Asia/Shanghai</span>
        <span>打开页面不调用模型 · 跟踪需单独开启</span>
      </footer>

      {drawer ? (
        <div
          className="d-drawer-backdrop"
          onClick={(e) => {
            if (e.target === e.currentTarget) {
              props.onDiscoveryAction?.('close');
            }
          }}
        >
          <aside
            ref={drawerRef}
            className="d-drawer"
            role="dialog"
            aria-modal="true"
            aria-labelledby="discovery-drawer-title"
          >
            <header>
              <div>
                <span className="d-mini-label">今日发现</span>
                <h2 id="discovery-drawer-title" tabIndex={-1}>
                  {drawer.kind === 'research'
                    ? '手动发起研究'
                    : drawer.kind === 'tracking'
                      ? '设置持续跟踪'
                      : '资料与版本'}
                </h2>
                <p>
                  {drawer.kind === 'research'
                    ? '先核对问题与资料，再明确提交。'
                    : drawer.kind === 'tracking'
                      ? '让下一次核查有明确的问题与条件。'
                      : '研究绑定选定版本，新增证据另记。'}
                </p>
              </div>
              <button
                type="button"
                className="d-close"
                data-discovery-close=""
                data-discovery-action="close"
                aria-label="关闭面板"
                onClick={() => props.onDiscoveryAction?.('close')}
              >
                <ShellIcon name="close" />
              </button>
            </header>

            <form
              data-discovery-form={drawer.kind}
              onSubmit={(e) => {
                e.preventDefault();
                if (drawer.kind === 'research' || drawer.kind === 'tracking') {
                  props.onDiscoverySubmit?.(drawer.kind);
                }
              }}
            >
              <div className="d-drawer-body">
                {rDraft?.error || tDraft?.error ? (
                  <StatusBanner tone="danger">{rDraft?.error || tDraft?.error}</StatusBanner>
                ) : null}

                {drawer.kind === 'source' && drawer.sourceMaterial ? (
                  <>
                    <h3>{drawer.sourceMaterial.title}</h3>
                    <p>{drawer.sourceMaterial.note}</p>
                    <dl className="d-review">
                      <div>
                        <dt>资料类型</dt>
                        <dd>{drawer.sourceMaterial.kind || '事件资料包'}</dd>
                      </div>
                      <div>
                        <dt>发布者</dt>
                        <dd>{drawer.sourceMaterial.publisher || '待核实'}</dd>
                      </div>
                      <div>
                        <dt>版本</dt>
                        <dd>{drawer.sourceMaterial.revision ?? '待核实'}</dd>
                      </div>
                      <div>
                        <dt>发布时间</dt>
                        <dd>{drawer.sourceMaterial.publishedAt || '待核实'}</dd>
                      </div>
                      <div>
                        <dt>采集时间</dt>
                        <dd>{drawer.sourceMaterial.acquiredAt || '待核实'}</dd>
                      </div>
                    </dl>
                  </>
                ) : null}

                {drawer.kind === 'research' && rDraft ? (
                  rDraft.prepared || rDraft.unknown ? (
                    <>
                      <div className="d-steps">
                        <span className="active">1 固定资料</span>
                        <span className={rDraft.prepared?.state === 'snapshot_ready' ? 'active' : ''}>
                          2 确认研究
                        </span>
                      </div>
                      <div className="d-confirm-notice">
                        <strong>
                          {rDraft.unknown
                            ? '操作结果尚未确认'
                            : rDraft.prepared?.state === 'snapshot_ready'
                              ? '资料已冻结 · 研究尚未提交'
                              : '研究准备状态'}
                        </strong>
                        <p>{rDraft.prepared?.state || '结果未知'}</p>
                      </div>
                      <dl className="d-review">
                        <div>
                          <dt>研究方式</dt>
                          <dd>{rDraft.targetMode === 'claw' ? 'Claw' : 'FinGPT'}</dd>
                        </div>
                        <div>
                          <dt>资料截止</dt>
                          <dd>{rDraft.prepared?.cutoff || rDraft.cutoff || '待核实'}</dd>
                        </div>
                        <div>
                          <dt>选定资料</dt>
                          <dd>{rDraft.materialIds.length} 份 · 以冻结原件为准</dd>
                        </div>
                      </dl>
                      <section className="d-review-question">
                        <h3>研究问题</h3>
                        <p>{rDraft.question}</p>
                      </section>
                      {rDraft.prepared?.scenarioRequirements?.length ? (
                        <details className="d-frozen-materials" open={Boolean(rDraft.prepared.scenarioIncomplete)}>
                          <summary>
                            场景要求 · {rDraft.prepared.scenarioRequirements.length} 项
                            {rDraft.prepared.scenarioIncomplete ? '（证据不完整）' : ''}
                          </summary>
                          <ul>
                            {rDraft.prepared.scenarioRequirements.map((req, rIdx) => (
                              <li key={`${req}-${rIdx}`}>{req}</li>
                            ))}
                          </ul>
                        </details>
                      ) : null}
                      {rDraft.prepared?.materials?.length ? (
                        <details className="d-frozen-materials">
                          <summary>
                            本次实际冻结的资料 · {rDraft.prepared.materials.length} 项
                          </summary>
                          <DiscoveryMaterialList materials={rDraft.prepared.materials} />
                        </details>
                      ) : null}
                    </>
                  ) : (
                    <>
                      {rDraft.selectionLoading ? (
                        <p className="d-inline-note" role="status">
                          正在核对当前资料…此步骤只读取资料。
                        </p>
                      ) : null}
                      {rDraft.selectionError ? (
                        <StatusBanner
                          tone="danger"
                          actions={
                            <Button
                              size="sm"
                              variant="secondary"
                              data-discovery-action="selection-refresh"
                              onClick={() => props.onDiscoveryAction?.('selection-refresh')}
                            >
                              重新读取当前资料
                            </Button>
                          }
                        >
                          {rDraft.selectionError}
                        </StatusBanner>
                      ) : null}
                      {discovery.scenarioError ? (
                        <StatusBanner tone="warning">{discovery.scenarioError}</StatusBanner>
                      ) : null}
                      <label className="d-field">
                        研究方式
                        <Select
                          id="discovery-research-mode"
                          name="target_mode"
                          data-discovery-field="target_mode"
                          value={rDraft.targetMode}
                          disabled={Boolean(rDraft.busy)}
                          onChange={(e) =>
                            props.onDiscoveryDraftChange?.('target_mode', e.currentTarget.value)
                          }
                        >
                          <option value="fingpt">FinGPT</option>
                          <option value="claw">Claw</option>
                        </Select>
                      </label>
                      <section className="d-scenario-fields">
                        <label className="d-field">
                          研究场景（可选）
                          <Select
                            id="discovery-scenario"
                            name="scenario_id"
                            data-discovery-field="scenario_id"
                            value={rDraft.scenarioId || ''}
                            disabled={Boolean(rDraft.busy)}
                            onChange={(e) =>
                              props.onDiscoveryDraftChange?.('scenario_id', e.currentTarget.value)
                            }
                          >
                            <option value="">自由主题交接（无固定场景）</option>
                            {(discovery.scenarios || []).map((sc) => (
                              <option key={sc.id} value={sc.id}>
                                {sc.name}
                                {sc.unavailable ? '（部分能力不可用）' : ''}
                              </option>
                            ))}
                          </Select>
                        </label>
                        {rDraft.scenarioId ? (
                          <div className="d-scenario-grid">
                            <label className="d-field">
                              截止时点
                              <input
                                id="discovery-as-of"
                                name="as_of"
                                type="date"
                                data-discovery-field="as_of"
                                disabled={Boolean(rDraft.busy)}
                                value={rDraft.asOf || ''}
                                onChange={(e) =>
                                  props.onDiscoveryDraftChange?.('as_of', e.currentTarget.value)
                                }
                              />
                            </label>
                            <label className="d-field">
                              对象类型
                              <Select
                                id="discovery-subject-kind"
                                name="subject_kind"
                                data-discovery-field="subject_kind"
                                disabled={Boolean(rDraft.busy)}
                                value={rDraft.subjectKind || 'topic'}
                                onChange={(e) =>
                                  props.onDiscoveryDraftChange?.('subject_kind', e.currentTarget.value)
                                }
                              >
                                <option value="topic">主题</option>
                                <option value="stock">个股</option>
                                <option value="industry">行业</option>
                              </Select>
                            </label>
                            <label className="d-field">
                              对象标识
                              <input
                                id="discovery-subject-identity"
                                name="subject_identity"
                                type="text"
                                data-discovery-field="subject_identity"
                                placeholder="例如 600519 或 AI 算力"
                                disabled={Boolean(rDraft.busy)}
                                value={rDraft.subjectIdentity || ''}
                                onChange={(e) =>
                                  props.onDiscoveryDraftChange?.('subject_identity', e.currentTarget.value)
                                }
                              />
                            </label>
                          </div>
                        ) : null}
                      </section>
                      <label className="d-field">
                        研究问题
                        <textarea
                          id="discovery-research-question"
                          name="question"
                          data-discovery-field="question"
                          rows={5}
                          required
                          maxLength={6000}
                          disabled={Boolean(rDraft.busy)}
                          value={rDraft.question}
                          onChange={(e) =>
                            props.onDiscoveryDraftChange?.('question', e.currentTarget.value)
                          }
                        />
                      </label>
                      <fieldset
                        className="d-material-selection"
                        disabled={Boolean(rDraft.busy || !rDraft.selectionReady)}
                      >
                        <legend className="sr-only">选择研究资料</legend>
                        {rDraft.selectionReady && drawer.theme?.materials?.length ? (
                          <DiscoveryMaterialList
                            materials={drawer.theme.materials}
                            selectedIds={rDraft.materialIds}
                            disabled={Boolean(rDraft.busy)}
                            onToggle={(next) =>
                              props.onDiscoveryDraftChange?.('material_ids', next)
                            }
                          />
                        ) : (
                          <p className="d-inline-note">当前资料核对完成后再选择研究依据。</p>
                        )}
                      </fieldset>
                    </>
                  )
                ) : null}

                {drawer.kind === 'tracking' && tDraft ? (
                  <>
                    <div className="d-tracking-status">
                      <Badge tone={tDraft.saved?.enabled ? 'success' : 'neutral'}>
                        {tDraft.unknown
                          ? '操作结果尚未确认'
                          : tDraft.saved?.enabled
                            ? '已开启'
                            : tDraft.saved
                              ? '已保存 · 未开启'
                              : '尚未开启'}
                      </Badge>
                      <p>保存草稿与开启跟踪是两个独立动作，创建不会立即执行。</p>
                    </div>
                    <label className="d-field">
                      核查条件
                      <textarea
                        id="discovery-track-condition"
                        name="condition"
                        data-discovery-field="condition"
                        rows={4}
                        maxLength={4000}
                        required
                        disabled={Boolean(tDraft.saved || tDraft.unknown || tDraft.busy)}
                        value={tDraft.condition}
                        onChange={(e) =>
                          props.onDiscoveryDraftChange?.('condition', e.currentTarget.value)
                        }
                      />
                    </label>
                    <div className="d-form-row">
                      <label className="d-field">
                        研究日程
                        <Select
                          id="discovery-track-frequency"
                          name="frequency"
                          data-discovery-field="frequency"
                          disabled={Boolean(tDraft.saved || tDraft.unknown || tDraft.busy)}
                          value={tDraft.frequency}
                          onChange={(e) =>
                            props.onDiscoveryDraftChange?.('frequency', e.currentTarget.value)
                          }
                        >
                          <option value="daily">每天</option>
                          <option value="weekly">每周五</option>
                        </Select>
                      </label>
                      <label className="d-field">
                        核查时间
                        <input
                          id="discovery-track-time"
                          type="time"
                          name="time"
                          data-discovery-field="time"
                          required
                          disabled={Boolean(tDraft.saved || tDraft.unknown || tDraft.busy)}
                          value={tDraft.time}
                          onChange={(e) =>
                            props.onDiscoveryDraftChange?.('time', e.currentTarget.value)
                          }
                        />
                      </label>
                    </div>
                  </>
                ) : null}
              </div>

              <footer>
                {drawer.kind === 'research' && rDraft ? (
                  rDraft.prepared?.state === 'snapshot_ready' && !rDraft.unknown ? (
                    <>
                      <Button
                        variant="secondary"
                        data-discovery-action="research-new"
                        disabled={Boolean(rDraft.busy)}
                        onClick={() => props.onDiscoveryAction?.('research-new')}
                      >
                        返回修改
                      </Button>
                      <span className="d-footer-note">提交可能产生模型费用</span>
                      <Button
                        variant="primary"
                        data-discovery-action="execute"
                        disabled={Boolean(rDraft.busy)}
                        onClick={() => props.onDiscoveryAction?.('execute')}
                      >
                        {rDraft.busy ? '正在受理…' : '确认并开始研究'}
                      </Button>
                    </>
                  ) : rDraft.prepared || rDraft.unknown ? (
                    <>
                      {rDraft.prepared?.state === 'session_configuration_required' &&
                      !rDraft.unknown ? (
                        <Button
                          variant="primary"
                          data-discovery-action="prepare-resume"
                          disabled={Boolean(rDraft.busy)}
                          onClick={() => props.onDiscoveryAction?.('prepare-resume')}
                        >
                          继续完成准备
                        </Button>
                      ) : null}
                      <Button
                        variant="secondary"
                        data-discovery-action="handoff-status"
                        disabled={Boolean(rDraft.busy)}
                        onClick={() => props.onDiscoveryAction?.('handoff-status')}
                      >
                        查询原交接状态
                      </Button>
                    </>
                  ) : (
                    <>
                      <span className="d-footer-note">这一步不调用模型</span>
                      <Button
                        type="submit"
                        variant="primary"
                        disabled={Boolean(
                          rDraft.busy || !rDraft.selectionReady || rDraft.selectionLoading,
                        )}
                      >
                        {rDraft.busy ? '核对并冻结中…' : '冻结资料，准备研究'}
                      </Button>
                    </>
                  )
                ) : drawer.kind === 'tracking' && tDraft ? (
                  tDraft.unknown ? (
                    <Button
                      variant="secondary"
                      data-discovery-action="track-status"
                      disabled={Boolean(tDraft.busy)}
                      onClick={() => props.onDiscoveryAction?.('track-status')}
                    >
                      查询跟踪状态
                    </Button>
                  ) : tDraft.saved ? (
                    <>
                      <Button
                        variant="secondary"
                        data-discovery-action="tracking-new"
                        disabled={Boolean(tDraft.busy)}
                        onClick={() => props.onDiscoveryAction?.('tracking-new')}
                      >
                        另建草稿
                      </Button>
                      <Button
                        variant={tDraft.saved.enabled ? 'secondary' : 'primary'}
                        data-discovery-action={
                          tDraft.saved.enabled ? 'track-disable' : 'track-enable'
                        }
                        disabled={Boolean(tDraft.busy)}
                        onClick={() =>
                          props.onDiscoveryAction?.(
                            tDraft.saved?.enabled ? 'track-disable' : 'track-enable',
                          )
                        }
                      >
                        {tDraft.saved.enabled ? '暂停跟踪' : '单独开启跟踪'}
                      </Button>
                    </>
                  ) : (
                    <>
                      <span className="d-footer-note">保存后仍为未开启</span>
                      <Button
                        type="submit"
                        variant="primary"
                        disabled={Boolean(
                          tDraft.busy ||
                            discovery.tracksAvailable === false ||
                            !tDraft.selectionReady ||
                            tDraft.selectionLoading,
                        )}
                      >
                        {tDraft.busy ? '保存中…' : '保存跟踪草稿'}
                      </Button>
                    </>
                  )
                ) : (
                  <Button
                    variant="secondary"
                    data-discovery-close=""
                    data-discovery-action="close"
                    onClick={() => props.onDiscoveryAction?.('close')}
                  >
                    关闭
                  </Button>
                )}
              </footer>
            </form>
          </aside>
        </div>
      ) : null}
    </div>
  );
}

function toLocalDatetimeInput(value?: string): string {
  if (!value) return '';
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return value.slice(0, 23);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, -1);
}

function HotWorkspaceView({ props }: { props: IntelWorkspaceProps }) {
  const hot = props.hot;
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

  if (!hot) return null;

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

  return (
    <section
      className="hot-reader"
      data-hot-workspace="true"
      aria-busy={Boolean(props.loading)}
    >
      <header className="page-header">
        <div>
          <span className="eyebrow">RESEARCH INTELLIGENCE</span>
          <h1>研究情报</h1>
          <p className="muted">本地热点与事件 · 共享事实与原文，按研究方向判断重要性。</p>
        </div>
        <a className="rwb-button" data-variant="secondary" href="#/settings/hot">
          运行配置
        </a>
      </header>

      <IntelNavStrip tabs={props.navTabs} />

      <div className="hot-status">
        <span>{hot.view === 'research' ? '已保存研究与报告' : statusLabel}</span>
        <span className="muted">显示时区：{hot.timezone}</span>
        {hot.modelBlocked ? <span className="muted">模型未就绪，保留待处理资料</span> : null}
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
          <header className="page-header">
            <div>
              <span className="eyebrow">RESEARCH INTELLIGENCE</span>
              <h1>机会与风险</h1>
              <p className="muted">关注对象的证据变化与待验证信号；扫描不会自动改写观点。</p>
            </div>
          </header>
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
            <a className="rwb-button" data-variant="secondary" href="#/assets?view=dossiers">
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
              const targetHref = `#/assets?view=dossiers&dossier=${encodeURIComponent(sig.dossierId)}`;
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
                const href = `#/assets?view=dossiers&dossier=${encodeURIComponent(item.id)}`;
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

function SearchWorkspaceView({ props }: { props: IntelWorkspaceProps }) {
  const search = props.search;
  const [selectedSource, setSelectedSource] = useState(search?.selectedSource || 'auto');
  const [queryText, setQueryText] = useState(search?.query || '');
  const [limitValue, setLimitValue] = useState(String(search?.limit ?? 20));

  useEffect(() => {
    setSelectedSource(search?.selectedSource || 'auto');
    setQueryText(search?.query || '');
    setLimitValue(String(search?.limit ?? 20));
  }, [search?.kind, search?.selectedSource, search?.query, search?.limit]);

  if (!search) return null;

  const canHandoff = Boolean(
    search.handoffSessionId && search.handoffDatasetIds?.length && !props.busy,
  );

  return (
    <section className="intel-page workbench-search-page" data-workbench-search="true">
      <header className="page-header workbench-header">
        <div>
          <span className="eyebrow">RESEARCH INTELLIGENCE</span>
          <h1>研究情报</h1>
          <p className="muted">按新闻、研报和公告检索研究主题，保存来源与截止时间后继续研究。</p>
        </div>
        <Button
          variant="secondary"
          disabled={Boolean(props.loading)}
          onClick={() => props.onRefresh?.()}
        >
          刷新目录与查询状态
        </Button>
      </header>

      <IntelNavStrip tabs={props.navTabs} />

      <nav className="workbench-tabs" aria-label="主题检索类型">
        {search.tabs.map((tab) => {
          const safeHref = sanitizeHref(tab.href) || '#';
          return (
            <a
              key={tab.id}
              href={safeHref}
              className={tab.active ? 'active' : undefined}
              aria-current={tab.active ? 'page' : undefined}
              data-workbench-kind={tab.id}
            >
              {tab.label}
            </a>
          );
        })}
      </nav>

      <GlassCard title={search.description} className="desk-hero">
        <p className="muted">
          {search.capability
            ? `${search.capability.description || '按需查询并保存真实数据快照'} · ${search.capability.sourceCount ?? 0} 个登记来源，${search.capability.callableSourceCount ?? 0} 个当前可调用。`
            : '能力目录尚未提供此查询，刷新后重试；已有查询快照仍保留。'}
        </p>
        <div className="button-row">
          <Button
            variant="primary"
            disabled={!canHandoff}
            onClick={() => props.onSearchHandoff?.('fingpt')}
          >
            带入 Harness Agent
          </Button>
        </div>
      </GlassCard>

      <form
        className="workbench-query-form"
        data-workbench-query=""
        onSubmit={(e) => {
          e.preventDefault();
          props.onSearchSubmit?.({
            source: selectedSource,
            query: queryText,
            limit: Number(limitValue) || 20,
          });
        }}
      >
        <div className="workbench-form-grid">
          <label>
            数据来源
            <Select
              name="source"
              value={selectedSource}
              onChange={(e) => setSelectedSource(e.currentTarget.value)}
            >
              {search.sourceOptions.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </Select>
          </label>
          <label htmlFor="workbench-query">
            {search.kind === 'market'
              ? '资讯关键词'
              : search.kind === 'industry'
                ? '行业、主题或公司'
                : '证券或关键词'}
            <input
              id="workbench-query"
              name="query"
              maxLength={120}
              required={search.kind !== 'market'}
              placeholder={
                search.kind === 'market'
                  ? '留空读取最新公开电报'
                  : search.kind === 'industry'
                    ? '例如 光模块产业链'
                    : '输入证券或关键词'
              }
              value={queryText}
              onChange={(e) => setQueryText(e.currentTarget.value)}
            />
          </label>
          {search.kind !== 'documents' ? (
            <label>
              条数
              <input
                name="limit"
                type="number"
                min={1}
                max={100}
                value={limitValue}
                onChange={(e) => setLimitValue(e.currentTarget.value)}
              />
            </label>
          ) : null}
        </div>
        {search.sourceFallbackNotice ? (
          <StatusBanner tone="warning">
            此前选择的来源当前不可调用，已回到自动选择；请核对来源后再提交。
          </StatusBanner>
        ) : null}
        <div className="button-row">
          <Button
            type="submit"
            variant="primary"
            data-workbench-run=""
            disabled={!search.callable || Boolean(props.busy)}
          >
            {search.callable ? '查询并生成快照' : '当前没有可调用来源'}
          </Button>
          <span className="muted small">查询只在提交后联网；页面打开不会取数或产生费用。</span>
        </div>
      </form>

      <section className="desk-result">
        {search.latestQuery ? (
          <>
            <div className="section-heading">
              <h2>最近查询</h2>
              <Badge
                tone={
                  search.latestQuery.status === 'completed'
                    ? 'success'
                    : search.latestQuery.status === 'failed'
                      ? 'danger'
                      : 'neutral'
                }
              >
                {search.latestQuery.status}
              </Badge>
            </div>
            <dl className="desk-metrics">
              <div>
                <dt>来源</dt>
                <dd>{search.latestQuery.provider || '未知'}</dd>
              </div>
              <div>
                <dt>结果</dt>
                <dd>{search.latestQuery.datasetStatus || '未知'}</dd>
              </div>
              <div>
                <dt>行数</dt>
                <dd>{String(search.latestQuery.rowCount ?? '未知')}</dd>
              </div>
              <div>
                <dt>截止时间</dt>
                <dd>{search.latestQuery.asOf || '来源未提供'}</dd>
              </div>
            </dl>
            {search.latestQuery.failureCode ? (
              <StatusBanner tone="danger">
                查询失败原因：{search.latestQuery.failureCode}
              </StatusBanner>
            ) : null}
            {search.latestQuery.missing?.length ? (
              <StatusBanner tone="warning">
                字段或样本缺口：{search.latestQuery.missing.join('、')}
              </StatusBanner>
            ) : null}
            {search.latestQuery.limitations?.length ? (
              <StatusBanner tone="info">
                使用边界与限制：{search.latestQuery.limitations.join('；')}
              </StatusBanner>
            ) : null}
          </>
        ) : (
          <StateView variant="empty" title="尚未查询">
            <p>选择参数后生成数据快照，再带入 Harness Agent 继续研究。</p>
          </StateView>
        )}
      </section>
    </section>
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

export function IntelWorkspace(props: IntelWorkspaceProps) {
  const headingId = useId();
  const topNotices = useMemo(() => props.notices || [], [props.notices]);

  return (
    <div className="rwb-intel-workspace" data-rwb-react-intel="true" aria-labelledby={headingId}>
      <span id={headingId} className="sr-only">
        {props.title || '研究情报'}
      </span>

      {topNotices.length ? (
        <div className="rwb-intel-notices">
          {topNotices.map((n, idx) => (
            <StatusBanner key={n.id || `intel-notice-${idx}`} tone={toTone(n.tone)}>
              {n.text}
            </StatusBanner>
          ))}
        </div>
      ) : null}

      {props.view === 'intel' ? <IntelFeedView props={props} /> : null}
      {props.view === 'discovery' ? <DiscoveryWorkspaceView props={props} /> : null}
      {props.view === 'hot' ? <HotWorkspaceView props={props} /> : null}
      {props.view === 'dossiers' ? <DossierWorkspaceView props={props} /> : null}
      {props.view === 'timeline' ? (
        <div className="intel-page">
          <IntelNavStrip tabs={props.navTabs} />
          <GlassSurface elevation="base" className="rwb-intel-timeline-host">
            {props.eventLab ? (
              <EventLabSection {...props.eventLab} />
            ) : (
              <StateView variant="empty" title="事件时间线加载中" />
            )}
          </GlassSurface>
        </div>
      ) : null}
      {props.view === 'search' ? <SearchWorkspaceView props={props} /> : null}
      {props.view === 'aihot' ? <AihotWorkspaceView props={props} /> : null}
    </div>
  );
}
