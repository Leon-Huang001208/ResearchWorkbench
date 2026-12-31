import React, { useEffect, useRef, useState } from 'react';
import {
  Button,
  RefreshButton,
  Select,
  StateView,
  StatusBanner,
} from '../../components';
import { ShellIcon } from '../../icons';
import { sanitizeHref } from '../../workspace-utils';
import type { IntelEventItem, IntelWorkspaceProps } from '../../workspace-types';
import { IntelNavStrip, safeExternalProps } from '../intel-shared';
import { IntelDetailDrawer } from './IntelDetailDrawer';

export function IntelFeedView({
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
