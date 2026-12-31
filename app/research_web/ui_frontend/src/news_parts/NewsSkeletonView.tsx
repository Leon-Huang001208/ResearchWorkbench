import React from 'react';

export function NewsSkeletonView() {
  return (
    <div className="rwb-nc-shell" data-news-center="true" data-nc-layout="institute-rail">
      <nav className="rwb-nc-rail" aria-label="实时资讯分类" aria-hidden="true">
        {[0, 1, 2, 3, 4, 5, 6].map((idx) => (
          <span key={idx} className="rwb-skel rwb-skel-tab is-wide" />
        ))}
      </nav>
      <section className="rwb-news-main" aria-label="实时资讯流">
        <div className="rwb-news-skeleton-list" role="status" aria-label="正在加载实时资讯">
          {[0, 1, 2, 3, 4].map((idx) => (
            <div key={idx} className="rwb-news-skeleton-card" aria-hidden="true">
              <div className="rwb-news-skeleton-meta">
                <span className="rwb-skel rwb-skel-clock" />
                <span className="rwb-skel rwb-skel-badge" />
                <span className="rwb-skel rwb-skel-badge is-short" />
              </div>
              <div className={`rwb-skel rwb-skel-title is-w${(idx % 3) + 1}`} />
              <div className="rwb-skel rwb-skel-line" />
            </div>
          ))}
        </div>
      </section>
      <aside className="rwb-news-sidebar" aria-label="重点排行与持仓自选">
        <section className="rwb-news-side-card">
          <h2 className="rwb-news-side-title">重点高热 Top 8</h2>
          <div className="rwb-news-skeleton-side" aria-hidden="true">
            {[0, 1, 2, 3, 4, 5].map((idx) => (
              <div key={idx} className="rwb-news-skeleton-rank">
                <span className="rwb-skel rwb-skel-num" />
                <span className={`rwb-skel rwb-skel-rank-bar is-w${(idx % 3) + 1}`} />
              </div>
            ))}
          </div>
        </section>
      </aside>
    </div>
  );
}
