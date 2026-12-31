import React, { useMemo, useState } from 'react';
import { Button } from '../../../components';
import { ShellIcon } from '../../../icons';
import type {
  HotInsightBriefing,
  HotInsightCluster,
} from '../../../workspace-types';
import { handoffToLogicIntake } from '../../intel-handoffs';
import { buildDiscoveryAssetHref, formatPctChip } from '../../intel-shared';
import { HotMicroSparkline, HotOverviewVisual } from './HotOverviewVisual';
import { stripHotTitlePrefix, type TrackedThemeItem } from './hot-helpers';

export interface HotInsightsListProps {
  hotInitialLoading: boolean;
  channelFilteredClusters: HotInsightCluster[];
  filteredClusters: HotInsightCluster[];
  stageCounts: {
    catalyst_start: number;
    main_trend: number;
    high_divergence: number;
    cooling: number;
  };
  activeChannel: string;
  setActiveChannel: React.Dispatch<React.SetStateAction<string>>;
  activeStageFilter: string;
  setActiveStageFilter: React.Dispatch<React.SetStateAction<string>>;
  sortMode: 'heat' | 'catalyst' | 'excess' | 'pulse';
  setSortMode: React.Dispatch<React.SetStateAction<'heat' | 'catalyst' | 'excess' | 'pulse'>>;
  clusterQuery: string;
  setClusterQuery: React.Dispatch<React.SetStateAction<string>>;
  compareIds: string[];
  setCompareIds: React.Dispatch<React.SetStateAction<string[]>>;
  compareClusters: HotInsightCluster[];
  toggleCompareCluster: (themeId: string) => void;
  setCompareDrawerOpen: React.Dispatch<React.SetStateAction<boolean>>;
  setSelectedClusterId: React.Dispatch<React.SetStateAction<string | null>>;
  setRefKindFilter: React.Dispatch<React.SetStateAction<string>>;
  setDetailRightTab: React.Dispatch<React.SetStateAction<'events' | 'reports' | 'wechat'>>;
  trackedMap: Record<string, TrackedThemeItem>;
  trackingBusyId: string | null;
  toggleTrackCluster: (cluster: HotInsightCluster) => void;
  watchlistExactMatch: (c: HotInsightCluster) => boolean;
  activeBriefings: HotInsightBriefing[];
  openAihotDigest: (kind?: 'daily' | 'weekly' | 'monthly') => void;
  openAihotStory: (storyId: string) => void;
  triggerHotHarness: (cluster: HotInsightCluster) => void;
  triggerQuickHarnessPrompt: (title: string, context: string, groupHint?: string) => void;
  triggerMorningBriefHarness: () => void;
}

export function HotInsightsList({
  hotInitialLoading,
  channelFilteredClusters,
  filteredClusters,
  stageCounts,
  activeChannel,
  setActiveChannel,
  activeStageFilter,
  setActiveStageFilter,
  sortMode,
  setSortMode,
  clusterQuery,
  setClusterQuery,
  compareIds,
  setCompareIds,
  compareClusters,
  toggleCompareCluster,
  setCompareDrawerOpen,
  setSelectedClusterId,
  setRefKindFilter,
  setDetailRightTab,
  trackedMap,
  trackingBusyId,
  toggleTrackCluster,
  watchlistExactMatch,
  activeBriefings,
  openAihotDigest,
  openAihotStory,
  triggerHotHarness,
  triggerQuickHarnessPrompt,
  triggerMorningBriefHarness,
}: HotInsightsListProps) {
  const [viewMode, setViewMode] = useState<'cards' | 'table'>('cards');
  const [radarOpen, setRadarOpen] = useState<boolean>(true);
  const [chartMode, setChartMode] = useState<'quadrant' | 'heatmap'>('quadrant');
  const [radarMetric, setRadarMetric] = useState<'return5d' | 'excess5d'>('return5d');
  const [expandedFlashId, setExpandedFlashId] = useState<string | null>(null);
  const [sidebarTab, setSidebarTab] = useState<string>('daily_reading');

  const resolvedSidebarBriefing = useMemo(() => {
    if (!activeBriefings.length) return null;
    return activeBriefings.find((b) => b.id === sidebarTab) || activeBriefings[0];
  }, [activeBriefings, sidebarTab]);

  return (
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
  );
}
