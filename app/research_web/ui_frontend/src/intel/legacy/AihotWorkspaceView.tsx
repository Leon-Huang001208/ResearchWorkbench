import React, { useEffect, useRef, useState } from 'react';
import {
  Button,
  GlassModal,
  StateView,
  StatusBanner,
} from '../../components';
import { SafeMarkdown, sanitizeHref } from '../../workspace-utils';
import type { IntelWorkspaceProps } from '../../workspace-types';
import { safeExternalProps } from '../intel-shared';
import { AihotManageView } from './AihotManageView';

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

export function AihotWorkspaceView({ props }: { props: IntelWorkspaceProps }) {
  const aihot = props.aihot;
  const pageRef = useRef<HTMLElement>(null);
  const [outlineOpen, setOutlineOpen] = useState(Boolean(aihot?.outlineOpen));

  useEffect(() => {
    setOutlineOpen(Boolean(aihot?.outlineOpen));
  }, [aihot?.outlineOpen]);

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
    return <AihotManageView aihot={aihot} props={props} sectionRef={pageRef} />;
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
