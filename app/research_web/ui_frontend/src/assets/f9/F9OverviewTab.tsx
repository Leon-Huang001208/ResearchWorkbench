import { Badge, StateView } from '../../components';
import { ShellIcon } from '../../icons';
import { sanitizeHref } from '../../workspace-utils';
import type { F9FeedTab, F9TabId, F9ViewModel } from '../../asset-f9-model';

export function F9OverviewTab({
  model,
  feedTab,
  loadingNews,
  loadingAnn,
  onFeedTabChange,
  onSelectTab,
  onAiPrompt,
}: {
  model: F9ViewModel;
  feedTab: F9FeedTab;
  loadingNews: boolean;
  loadingAnn: boolean;
  onFeedTabChange: (tab: F9FeedTab) => void;
  onSelectTab: (tab: F9TabId) => void;
  onAiPrompt: (id: string) => void;
}) {
  const isStock = !model.assetType || model.assetType === 'stock';
  const isFundLike = model.assetType === 'fund' || model.assetType === 'etf';

  const statsNode = model.keyStats.length ? (
    model.keyStats.map((row) => (
      <div key={row.label} className="rwb-f9-kv-row">
        <span className="rwb-f9-kv-k">{row.label}</span>
        <strong className={`rwb-f9-kv-v${row.tone && row.tone !== 'flat' ? ` tone-${row.tone}` : ''}`}>
          {row.value}
        </strong>
      </div>
    ))
  ) : (
    <div className="rwb-f9-empty">暂无关键统计快照</div>
  );

  const profileNode = model.profileRows.length ? (
    <div className="rwb-f9-profile-list">
      {model.profileRows.map((r) => (
        <div key={r.label} className="rwb-f9-profile-row">
          <span className="rwb-f9-kv-k">{r.label}</span>
          <span className="rwb-f9-profile-v" data-tooltip={r.value}>
            {r.value}
          </span>
        </div>
      ))}
    </div>
  ) : null;

  const aiGrid = (
    <div className="rwb-f9-ai-grid" aria-label="AI 投研速览入口">
      {model.aiPrompts.map((item) => (
        <button
          key={item.id}
          type="button"
          className="rwb-f9-ai-tile"
          data-f9-ai={item.id}
          onClick={() => onAiPrompt(item.id)}
        >
          <strong>
            <span>{item.title}</span>
            <em aria-hidden="true">
              <ShellIcon name="externalLink" />
            </em>
          </strong>
          <small>{item.desc}</small>
        </button>
      ))}
    </div>
  );

  if (!isStock) {
    const parsedWeights = model.fundTopHoldings.map((h) => {
      const n = parseFloat(String(h.weight || '').replace(/[^\d.-]/g, ''));
      return Number.isFinite(n) && n > 0 ? n : 0;
    });
    const maxW = Math.max(...parsedWeights, 0.01);
    const introHeading = isFundLike ? '基金概览' : model.assetType === 'index' ? '指数概览' : '品种概览';

    return (
      <div className="rwb-f9-grid">
        <div className="rwb-f9-left">
          <section className="rwb-f9-sec">
            <div className="rwb-f9-sec-head">
              <h3>{introHeading}</h3>
              <button
                type="button"
                className="rwb-f9-link"
                data-f9-tab="materials"
                onClick={() => onSelectTab('materials')}
              >
                完整档案 →
              </button>
            </div>
            <p className="rwb-f9-intro">
              {model.intro || '暂无详细说明，可点击「完整档案」或刷新获取。'}
            </p>
            {aiGrid}
          </section>

          {isFundLike ? (
            <section className="rwb-f9-sec">
              <div className="rwb-f9-sec-head">
                <h3>
                  前十大重仓股
                  {model.latestHoldingPeriod ? (
                    <>
                      {' '}
                      <span className="rwb-f9-sec-meta">{model.latestHoldingPeriod}</span>
                    </>
                  ) : null}
                </h3>
                <button
                  type="button"
                  className="rwb-f9-link"
                  data-f9-tab="holdings"
                  onClick={() => onSelectTab('holdings')}
                >
                  完整持仓 →
                </button>
              </div>
              {model.fundTopHoldings.length ? (
                <div className="rwb-f9-feed-list rwb-f9-holdings-list">
                  {model.fundTopHoldings.map((h, idx) => {
                    const pct = Math.min(100, Math.max(4, Math.round((parsedWeights[idx] / maxW) * 100)));
                    const safeHoldingHref = h.href ? sanitizeHref(h.href) : undefined;
                    return (
                      <div key={`${h.code || h.name}-${idx}`} className="rwb-f9-feed-row is-holding">
                        <span className={`rwb-f9-holding-rank${idx < 3 ? ' is-top' : ''}`}>{idx + 1}</span>
                        {safeHoldingHref ? (
                          <a className="rwb-f9-feed-title rwb-f9-holding-link" href={safeHoldingHref}>
                            <span>{h.name}</span>
                            {h.code ? <span className="rwb-f9-holding-code">{h.code}</span> : null}
                          </a>
                        ) : (
                          <span className="rwb-f9-feed-title">
                            <span>{h.name}</span>
                            {h.code ? <span className="rwb-f9-holding-code">{h.code}</span> : null}
                          </span>
                        )}
                        <span className="rwb-f9-holding-bar" aria-hidden="true">
                          <i style={{ width: `${pct}%` }} />
                        </span>
                        <strong className="rwb-f9-kv-v">{h.weight}</strong>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <div className="rwb-f9-empty">正在读取基金重仓股或暂无公开股票持仓</div>
              )}
            </section>
          ) : null}
        </div>

        <div className="rwb-f9-right">
          <section className="rwb-f9-sec">
            <div className="rwb-f9-sec-head">
              <h3>{isFundLike ? '净值与收益统计' : '行情与区间统计'}</h3>
              {model.quoteDate ? <span className="rwb-f9-sec-meta">{model.quoteDate}</span> : null}
            </div>
            <div className="rwb-f9-kv-grid" data-f9-kv-grid="1">
              {statsNode}
            </div>
          </section>
          {profileNode ? (
            <section className="rwb-f9-sec">
              <div className="rwb-f9-sec-head">
                <h3>核心档案</h3>
                <button
                  type="button"
                  className="rwb-f9-link"
                  data-f9-tab="materials"
                  onClick={() => onSelectTab('materials')}
                >
                  全部字段 →
                </button>
              </div>
              {profileNode}
            </section>
          ) : null}
        </div>
      </div>
    );
  }

  const feedItems = feedTab === 'announcements' ? model.recentAnnouncements : model.recentNews;
  const feedAvailable = !/\.(HK|US)$/.test(model.symbol);
  const isFeedLoading = feedAvailable && (feedTab === 'announcements' ? loadingAnn : loadingNews);

  return (
    <div className="rwb-f9-grid">
      <div className="rwb-f9-left">
        <section className="rwb-f9-sec">
          <div className="rwb-f9-sec-head">
            <h3>公司简介</h3>
            <button
              type="button"
              className="rwb-f9-link"
              data-f9-tab="materials"
              onClick={() => onSelectTab('materials')}
            >
              完整档案 →
            </button>
          </div>
          <p className="rwb-f9-intro">
            {model.intro || '暂无公司简介，可点击「完整档案」或刷新获取。'}
          </p>
          {model.operationsHighlights.length ? (
            <div className="rwb-f9-ops-preview" aria-label="核心经营要点">
              {model.operationsHighlights.map((op, idx) => (
                <div key={`${op.category}-${idx}`} className={`rwb-f9-ops-item${op.isPoint ? ' is-key' : ''}`}>
                  <div className="rwb-f9-ops-head">
                    <span className="rwb-f9-ops-cat">{op.category}</span>
                    {op.keyword && op.keyword !== op.category ? (
                      <strong className="rwb-f9-ops-kw">{op.keyword}</strong>
                    ) : null}
                    {op.isPoint ? <Badge tone="info">重点</Badge> : null}
                  </div>
                  <p className="rwb-f9-ops-txt">{op.snippet}</p>
                </div>
              ))}
            </div>
          ) : null}
          <div className="rwb-f9-ai-block">
            <div className="rwb-f9-ai-head">
              <span>AI 专题深研</span>
            </div>
            {aiGrid}
          </div>
        </section>

        <section className="rwb-f9-sec">
          <div className="rwb-f9-sec-head">
            <div className="rwb-f9-feed-tabs" role="tablist" aria-label="速览动态切换">
              <button
                type="button"
                role="tab"
                aria-selected={feedTab === 'news'}
                className={`rwb-f9-feed-tab${feedTab === 'news' ? ' is-active' : ''}`}
                data-f9-feed="news"
                onClick={() => onFeedTabChange('news')}
              >
                最新资讯
              </button>
              <span className="rwb-f9-sep" aria-hidden="true">
                ·
              </span>
              <button
                type="button"
                role="tab"
                aria-selected={feedTab === 'announcements'}
                className={`rwb-f9-feed-tab${feedTab === 'announcements' ? ' is-active' : ''}`}
                data-f9-feed="announcements"
                onClick={() => onFeedTabChange('announcements')}
              >
                重要公告
              </button>
            </div>
            {feedAvailable && (
              <button
                type="button"
                className="rwb-f9-link"
                data-f9-tab={feedTab === 'announcements' ? 'announcements' : 'news'}
                onClick={() => onSelectTab(feedTab === 'announcements' ? 'announcements' : 'news')}
              >
                更多 →
              </button>
            )}
          </div>
          <div className="rwb-f9-feed-list">
            {feedItems.length ? (
              feedItems.map((item) => {
                const safeUrl = item.href ? sanitizeHref(item.href) : undefined;
                return (
                  <div key={item.id} className="rwb-f9-feed-row">
                    <span className="rwb-f9-feed-date">{item.date}</span>
                    {safeUrl ? (
                      <a
                        className="rwb-f9-feed-title"
                        href={safeUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        data-tooltip={item.title}
                      >
                        {item.title}
                      </a>
                    ) : (
                      <span className="rwb-f9-feed-title" data-tooltip={item.title}>
                        {item.title}
                      </span>
                    )}
                    <span className="rwb-f9-feed-src">{item.source}</span>
                  </div>
                );
              })
            ) : isFeedLoading ? (
              <StateView variant="loading" layout="feed" title="正在同步实时动态" />
            ) : (
              <div className="rwb-f9-empty">
                {!feedAvailable ? '该市场暂未接入此专题' : feedTab === 'announcements' ? '近 30 日暂无公司公告' : '暂无相关个股资讯'}
              </div>
            )}
          </div>
        </section>
      </div>

      <div className="rwb-f9-right">
        <section className="rwb-f9-sec">
          <div className="rwb-f9-sec-head">
            <h3>关键统计</h3>
            {model.latestFinPeriod ? <span className="rwb-f9-sec-meta">{model.latestFinPeriod}</span> : null}
          </div>
          <div className="rwb-f9-kv-grid" data-f9-kv-grid="1">
            {statsNode}
          </div>
        </section>

        <section className="rwb-f9-sec">
          <div className="rwb-f9-sec-head">
            <h3>营收与净利趋势</h3>
            <button
              type="button"
              className="rwb-f9-link"
              data-f9-tab="financials"
              onClick={() => onSelectTab('financials')}
            >
              财务明细 →
            </button>
          </div>
          {model.miniBars.length ? (
            <>
              <div className="rwb-f9-mini-legend" aria-hidden="true">
                <span>
                  <i className="is-rev" />
                  营业总收入
                </span>
                <span>
                  <i className="is-np" />
                  {/\.(HK|US)$/.test(model.symbol) ? '净利润' : '归母净利润'}
                </span>
              </div>
              <div className="rwb-f9-mini-chart" role="img" aria-label="营收与归母净利润趋势">
                {model.miniBars.map((b) => (
                  <div
                    key={b.label}
                    className="rwb-f9-bar-col"
                    data-tooltip={`${b.label}｜营收 ${b.revText}｜归母净利 ${b.npText}`}
                  >
                    <div className="rwb-f9-bar-pair">
                      <span className="rwb-f9-bar-rev" style={{ height: `${b.revPct}%` }} />
                      <span className="rwb-f9-bar-np" style={{ height: `${b.npPct}%` }} />
                    </div>
                    <span className="rwb-f9-bar-lbl">{b.label}</span>
                  </div>
                ))}
              </div>
            </>
          ) : null}
          {profileNode}
        </section>
      </div>
    </div>
  );
}
