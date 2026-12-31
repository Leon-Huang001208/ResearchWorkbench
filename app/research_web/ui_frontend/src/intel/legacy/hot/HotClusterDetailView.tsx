import React from 'react';
import { Button } from '../../../components';
import { ShellIcon } from '../../../icons';
import { sanitizeHref } from '../../../workspace-utils';
import type { HotInsightCluster } from '../../../workspace-types';
import { handoffToLogicIntake } from '../../intel-handoffs';
import {
  buildDiscoveryAssetHref,
  formatPctChip,
  safeExternalProps,
} from '../../intel-shared';
import {
  stripHotTitlePrefix,
  type HotThemeEnrichment,
  type TrackedThemeItem,
} from './hot-helpers';

export interface HotClusterDetailViewProps {
  allClusters: HotInsightCluster[];
  selectedCluster: HotInsightCluster;
  selectedEnrichment?: { loading: boolean; data: HotThemeEnrichment | null; error: string };
  refKindFilter: string;
  setRefKindFilter: React.Dispatch<React.SetStateAction<string>>;
  detailRightTab: 'events' | 'reports' | 'wechat';
  setDetailRightTab: React.Dispatch<React.SetStateAction<'events' | 'reports' | 'wechat'>>;
  setSelectedClusterId: React.Dispatch<React.SetStateAction<string | null>>;
  trackedMap: Record<string, TrackedThemeItem>;
  trackingBusyId: string | null;
  toggleTrackCluster: (cluster: HotInsightCluster) => void;
  loadThemeEnrichment: (themeId: string, forceRefresh?: boolean) => void;
  triggerHotHarness: (cluster: HotInsightCluster) => void;
  triggerQuickHarnessPrompt: (title: string, context: string, groupHint?: string) => void;
}

export function HotClusterDetailView({
  allClusters,
  selectedCluster,
  selectedEnrichment,
  refKindFilter,
  setRefKindFilter,
  detailRightTab,
  setDetailRightTab,
  setSelectedClusterId,
  trackedMap,
  trackingBusyId,
  toggleTrackCluster,
  loadThemeEnrichment,
  triggerHotHarness,
  triggerQuickHarnessPrompt,
}: HotClusterDetailViewProps) {
  return (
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
  );
}
