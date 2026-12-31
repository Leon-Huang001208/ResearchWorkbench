import React from 'react';
import { Button, StatusBanner } from '../../../components';
import { sanitizeHref } from '../../../workspace-utils';
import type { HotInsightCluster } from '../../../workspace-types';
import {
  buildDiscoveryAssetHref,
  formatPctChip,
  safeExternalProps,
} from '../../intel-shared';
import type { HotAihotDrawerState } from './hot-helpers';

export interface HotInsightDrawersProps {
  compareDrawerOpen: boolean;
  setCompareDrawerOpen: React.Dispatch<React.SetStateAction<boolean>>;
  compareClusters: HotInsightCluster[];
  triggerCompareHarness: () => void;
  setSelectedClusterId: React.Dispatch<React.SetStateAction<string | null>>;
  setRefKindFilter: React.Dispatch<React.SetStateAction<string>>;
  setDetailRightTab: React.Dispatch<React.SetStateAction<'events' | 'reports' | 'wechat'>>;
  aihotDrawer: HotAihotDrawerState;
  setAihotDrawer: React.Dispatch<React.SetStateAction<HotAihotDrawerState>>;
  openAihotDigest: (kind?: 'daily' | 'weekly' | 'monthly') => void;
}

export function HotInsightDrawers({
  compareDrawerOpen,
  setCompareDrawerOpen,
  compareClusters,
  triggerCompareHarness,
  setSelectedClusterId,
  setRefKindFilter,
  setDetailRightTab,
  aihotDrawer,
  setAihotDrawer,
  openAihotDigest,
}: HotInsightDrawersProps) {
  return (
    <>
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
    </>
  );
}
