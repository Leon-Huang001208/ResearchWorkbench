import { useCallback, useEffect, useState } from 'react';
import {
  Badge,
  Button,
  RefreshButton,
  StateView,
  StatusBanner,
  notifyToast,
  type Tone,
} from './components';
import { ShellIcon } from './icons';
import { DataTable, type DataTableColumn, type DataTableRow } from './workspace-utils';
import { fetchLogicRadar, fmtNumber, fmtSignedPct, refreshLogicRadar } from './logic-api';
import type { LogicRadarSnapshot, LogicRadarSummary } from './logic-types';

export interface LogicRadarPanelProps {
  refreshTick: number;
  onNavigate: (hash: string) => void;
  onSummaryLoaded?: (summary: LogicRadarSummary) => void;
}

const ANOMALY_TYPE_LABELS: Record<string, string> = {
  volume_spike: '放量异动',
  breakout: '趋势突破',
  price_breakout: '放量突破',
  price_breakdown: '放量破位',
  divergence: '板块背离',
  sector_divergence_leader: '板块领涨背离',
  sector_divergence_laggard: '板块掉队背离',
  limit_move: '大幅波动',
  anomaly: '盘面异动',
};

function formatAnomalyLabel(item: { anomaly_type?: string; anomaly_label?: string }): string {
  if (item.anomaly_label) {
    return item.anomaly_label
      .split(' · ')
      .map((part) => ANOMALY_TYPE_LABELS[part.trim()] || part.trim())
      .join(' · ');
  }
  const key = item.anomaly_type || 'anomaly';
  return ANOMALY_TYPE_LABELS[key] || key;
}

function anomalyTone(severity: string | undefined): Tone {
  if (severity === 'danger' || severity === 'high') return 'danger';
  if (severity === 'warning' || severity === 'medium') return 'warning';
  return 'info';
}

function triggerStatusMeta(status: string): { label: string; tone: Tone } {
  if (status === 'dual_triggered') return { label: '双触发唤醒', tone: 'danger' };
  if (status === 'single_warn') return { label: '单触发预警', tone: 'warning' };
  return { label: '休眠静默', tone: 'neutral' };
}

function trendLabel(trend: string | null | undefined): string {
  if (trend === 'up') return '趋势上行';
  if (trend === 'flat') return '横盘震荡';
  if (trend === 'down') return '趋势走弱';
  return '待核验';
}

export function LogicRadarPanel({
  refreshTick,
  onNavigate,
  onSummaryLoaded,
}: LogicRadarPanelProps) {
  const [snapshot, setSnapshot] = useState<LogicRadarSnapshot | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');

  const loadRadar = useCallback(
    async (signal?: AbortSignal) => {
      if (!snapshot) setLoading(true);
      setError('');
      try {
        const next = await fetchLogicRadar(signal);
        setSnapshot(next);
        onSummaryLoaded?.(next.summary);
      } catch (err: unknown) {
        if (err && typeof err === 'object' && 'name' in err && (err as { name?: string }).name === 'AbortError') {
          return;
        }
        setError(err instanceof Error ? err.message : '加载四源共识迁移雷达失败');
      } finally {
        setLoading(false);
      }
    },
    [onSummaryLoaded, snapshot],
  );

  useEffect(() => {
    const controller = new AbortController();
    void loadRadar(controller.signal);
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refreshTick]);

  const handleManualRefresh = async () => {
    setRefreshing(true);
    setError('');
    try {
      const fresh = await refreshLogicRadar();
      setSnapshot(fresh);
      onSummaryLoaded?.(fresh.summary);
      notifyToast(
        `四源雷达巡检完成：检出 ${fresh.summary.total_alerts} 条有效迁移信号`,
        { tone: 'success' },
      );
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : '刷新四源雷达失败';
      setError(msg);
      notifyToast(msg, { tone: 'error' });
    } finally {
      setRefreshing(false);
    }
  };

  if (loading && !snapshot) {
    return <StateView variant="loading" layout="feed" title="正在汇聚四源共识迁移雷达" />;
  }

  const summary = snapshot?.summary || {
    price_anomaly_count: 0,
    keyword_surge_count: 0,
    overseas_suppressed_count: 0,
    dual_triggered_count: 0,
    single_warn_count: 0,
    total_alerts: 0,
  };
  const priceAnomalies = snapshot?.price_anomalies || [];
  const keywordMutations = snapshot?.keyword_mutations || [];
  const overseasAnchors = snapshot?.overseas_anchors || [];
  const watchlistTriggers = snapshot?.watchlist_triggers || [];

  const keywordCols: DataTableColumn[] = [
    { key: 'keyword', label: '突变关键词', align: 'left' },
    { key: 'c7', label: '近 7D', align: 'right' },
    { key: 'c30', label: '前 30D', align: 'right' },
    { key: 'ratio', label: '增速倍数', align: 'right' },
    { key: 'theme', label: '映射主线', align: 'left' },
    { key: 'samples', label: '样本出处', align: 'left' },
  ];

  const keywordRows: DataTableRow[] = keywordMutations.map((item, idx) => {
    const sampleText = (item.sample_docs || [])
      .map((doc) => (doc.date ? `${doc.title} (${doc.date})` : doc.title))
      .filter(Boolean)
      .join('；');
    return {
      id: `${item.keyword}-${idx}`,
      cells: {
        keyword: (
          <div className="rwb-logic-inline-actions">
            <strong>{item.keyword}</strong>
            {item.is_surging ? <Badge tone="warning" size="sm">加速升温</Badge> : null}
          </div>
        ),
        c7: <span className="rwb-logic-num">{item.count_7d}</span>,
        c30: <span className="rwb-logic-num">{item.count_30d}</span>,
        ratio: (
          <span className={`rwb-logic-num ${item.is_surging ? 'rwb-logic-warning' : ''}`}>
            {typeof item.velocity_ratio === 'number' && Number.isFinite(item.velocity_ratio)
              ? `${fmtNumber(item.velocity_ratio, 2)}x`
              : '--'}
          </span>
        ),
        theme: item.theme_slug ? (
          <button
            type="button"
            className="rwb-logic-link-btn"
            onClick={() => onNavigate(`#/frameworks/themes/${encodeURIComponent(item.theme_slug!)}`)}
          >
            {item.theme_name || item.theme_slug}
          </button>
        ) : (
          <span className="rwb-logic-muted">未映射</span>
        ),
        samples: (
          <span className="rwb-logic-ellipsis rwb-logic-muted" data-tooltip={sampleText || undefined}>
            {sampleText || '--'}
          </span>
        ),
      },
    };
  });

  const coverageNote =
    snapshot?.coverage?.note ||
    (snapshot?.coverage?.pit_available
      ? 'PIT 历史湖已挂载，支持盘面量价反查与观察池放量巡检'
      : snapshot?.coverage?.pit_reason || 'PIT 湖未挂载，盘面量价频道诚实降级，其余频道正常巡检');

  return (
    <div className="rwb-logic-section-stack" data-logic-radar-panel="true">
      {error ? (
        <StatusBanner
          tone="danger"
          title="四源雷达刷新异常"
          actions={
            <Button variant="ghost" size="sm" onClick={() => { void loadRadar(); }}>
              重试
            </Button>
          }
        >
          {error}
        </StatusBanner>
      ) : null}

      {/* Radar Header: honest timestamp, coverage note & RefreshButton */}
      <div className="rwb-logic-radar-head">
        <div className="rwb-logic-header-left">
          <div className="rwb-logic-row-head">
            <ShellIcon name="radar" className="ui-icon" />
            <h3 style={{ margin: 0, fontSize: 'var(--text-base)', fontWeight: 'var(--weight-semibold)' }}>
              四源共识迁移雷达
            </h3>
            <Badge tone={snapshot?.coverage?.pit_available ? 'success' : 'warning'} size="sm">
              {snapshot?.coverage?.pit_available ? 'PIT 湖在线' : 'PIT 湖降级'}
            </Badge>
            {snapshot?.cached ? <Badge tone="neutral" size="sm">快照缓存</Badge> : null}
          </div>
          <div className="rwb-logic-radar-meta">
            <span className="rwb-logic-num">
              巡检时间：{snapshot?.computed_at ? snapshot.computed_at.replace('T', ' ').slice(0, 19) : '尚未巡检'}
            </span>
            <span>{coverageNote}</span>
          </div>
        </div>

        <RefreshButton
          label="立即巡检"
          loading={refreshing}
          onClick={() => { void handleManualRefresh(); }}
        />
      </div>

      {/* Flat Hairline 4-Channel KPI Strip (zero vertical dividers) */}
      <section className="rwb-logic-kpi-strip" aria-label="四源雷达信号汇总">
        <div className="rwb-logic-kpi-item">
          <span className="rwb-logic-kpi-label">① 盘面异动反查</span>
          <span className="rwb-logic-kpi-value rwb-logic-num">{summary.price_anomaly_count}</span>
          <span className="rwb-logic-kpi-meta">
            {snapshot?.price_anomalies_status === 'unavailable' ? 'PIT 湖暂不可用' : '放量突破与背离归因'}
          </span>
        </div>
        <div className="rwb-logic-kpi-item">
          <span className="rwb-logic-kpi-label">② 词频突变 (7D/30D)</span>
          <span className="rwb-logic-kpi-value rwb-logic-num">{summary.keyword_surge_count}</span>
          <span className="rwb-logic-kpi-meta">产业支线叙事升温</span>
        </div>
        <div className="rwb-logic-kpi-item">
          <span className="rwb-logic-kpi-label">③ 海外龙头锚压制</span>
          <span
            className={`rwb-logic-kpi-value rwb-logic-num ${summary.overseas_suppressed_count > 0 ? 'rwb-logic-danger' : ''}`}
          >
            {summary.overseas_suppressed_count}
          </span>
          <span className="rwb-logic-kpi-meta">共跟踪 {overseasAnchors.length} 个前瞻锚</span>
        </div>
        <div className="rwb-logic-kpi-item">
          <span className="rwb-logic-kpi-label">④ 观察池双触发</span>
          <span
            className={`rwb-logic-kpi-value rwb-logic-num ${summary.dual_triggered_count > 0 ? 'rwb-logic-warning' : ''}`}
          >
            {summary.dual_triggered_count}
          </span>
          <span className="rwb-logic-kpi-meta">单触发预警 {summary.single_warn_count} 只</span>
        </div>
      </section>

      {/* Channel 1: Price/Volume Anomaly & Attribution */}
      <section className="rwb-logic-radar-channel" data-radar-channel="price_anomalies">
        <div className="rwb-logic-radar-channel-head">
          <h4 className="rwb-logic-radar-channel-title">
            <ShellIcon name="activity" className="ui-icon" />
            <span>① 盘面异动反查归因</span>
            <span className="rwb-logic-count">{priceAnomalies.length}</span>
          </h4>
          {snapshot?.price_anomalies_status === 'unavailable' ? (
            <Badge tone="warning" size="sm">数据源暂不可用</Badge>
          ) : null}
        </div>

        {snapshot?.price_anomalies_status === 'unavailable' ? (
          <p className="rwb-logic-row-desc">
            {snapshot.price_anomalies_note || '未挂载本地 WorkDisk PIT 历史湖，暂无法自动计算个股放量突破与板块背离。'}
          </p>
        ) : priceAnomalies.length === 0 ? (
          <p className="rwb-logic-row-desc">
            {snapshot?.price_anomalies_note || '当前标的库与观察池未检出显著量价异动或板块背离。'}
          </p>
        ) : (
          <div className="rwb-logic-list">
            {priceAnomalies.map((item) => (
              <div key={item.id} className="rwb-logic-row">
                <div className="rwb-logic-row-main">
                  <div className="rwb-logic-row-head">
                    <Badge tone={anomalyTone(item.severity)} size="sm">
                      {formatAnomalyLabel(item)}
                    </Badge>
                    <button
                      type="button"
                      className="rwb-logic-link-btn"
                      onClick={() =>
                        onNavigate(`#/frameworks/entities/${encodeURIComponent(item.entity_id || item.symbol)}`)
                      }
                    >
                      <strong>{item.name}</strong>
                      <span className="rwb-logic-mono rwb-logic-muted" style={{ fontSize: 'var(--text-xs)' }}>
                        {item.symbol}
                      </span>
                    </button>
                    <div className="rwb-logic-radar-metrics">
                      <span
                        className={`rwb-logic-num ${
                          (item.change_pct ?? 0) > 0
                            ? 'rwb-logic-up'
                            : (item.change_pct ?? 0) < 0
                              ? 'rwb-logic-down'
                              : ''
                        }`}
                      >
                        {fmtSignedPct(item.change_pct)}
                      </span>
                      {typeof item.volume_ratio === 'number' ? (
                        <span className="rwb-logic-num rwb-logic-muted">
                          量比 {fmtNumber(item.volume_ratio, 2)}x
                        </span>
                      ) : null}
                      {item.trade_date ? (
                        <span className="rwb-logic-num rwb-logic-muted">{item.trade_date}</span>
                      ) : null}
                    </div>
                  </div>
                  {item.summary ? <p className="rwb-logic-row-desc">{item.summary}</p> : null}
                  <div className="rwb-logic-row-meta">
                    {item.theme_slug ? (
                      <button
                        type="button"
                        className="rwb-logic-link-btn"
                        onClick={() => onNavigate(`#/frameworks/themes/${encodeURIComponent(item.theme_slug!)}`)}
                      >
                        归因主线：{item.theme_name || item.theme_slug}
                      </button>
                    ) : null}
                  </div>
                  {item.attributed_claims && item.attributed_claims.length > 0 ? (
                    <div className="rwb-logic-radar-sublist">
                      {item.attributed_claims.slice(0, 2).map((cl, idx) => (
                        <span
                          key={cl.id || idx}
                          className="rwb-logic-ellipsis"
                          data-tooltip={cl.title}
                        >
                          关联命题：{cl.title}
                          {cl.source_label ? ` · ${cl.source_label}` : ''}
                        </span>
                      ))}
                    </div>
                  ) : null}
                </div>
                <div className="rwb-logic-row-actions">
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() =>
                      onNavigate(`#/frameworks/entities/${encodeURIComponent(item.entity_id || item.symbol)}`)
                    }
                  >
                    标的档案
                  </Button>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Channel 2: Keyword Velocity Mutation (7D vs 30D) */}
      <section className="rwb-logic-radar-channel" data-radar-channel="keyword_mutations">
        <div className="rwb-logic-radar-channel-head">
          <h4 className="rwb-logic-radar-channel-title">
            <ShellIcon name="flame" className="ui-icon" />
            <span>② 词频突变雷达 (7D vs 30D)</span>
            <span className="rwb-logic-count">{keywordMutations.length}</span>
          </h4>
          {snapshot?.keyword_mutations_note ? (
            <span className="rwb-logic-muted" style={{ fontSize: 'var(--text-xs)' }}>
              {snapshot.keyword_mutations_note}
            </span>
          ) : null}
        </div>

        <DataTable
          ariaLabel="词频突变雷达 7D 对比 30D"
          columns={keywordCols}
          rows={keywordRows}
          dense
          emptyTitle="暂无词频显著突变"
          emptyText="持续通过「+ 投料拆解」或情报转入积累研报与纪要后，系统将自动捕捉 7D 较 30D 加速升温的细分关键词。"
        />
      </section>

      {/* Channel 3: Overseas Pricing Anchors */}
      <section className="rwb-logic-radar-channel" data-radar-channel="overseas_anchors">
        <div className="rwb-logic-radar-channel-head">
          <h4 className="rwb-logic-radar-channel-title">
            <ShellIcon name="globe" className="ui-icon" />
            <span>③ 海外龙头定价锚</span>
            <span className="rwb-logic-count">{overseasAnchors.length}</span>
          </h4>
          {snapshot?.overseas_anchors_note ? (
            <span className="rwb-logic-muted" style={{ fontSize: 'var(--text-xs)' }}>
              {snapshot.overseas_anchors_note}
            </span>
          ) : null}
        </div>

        {overseasAnchors.length === 0 ? (
          <p className="rwb-logic-row-desc">各主线暂未配置海外龙头定价锚，可在主线「编辑定锚」中添加美/港/韩前瞻标的。</p>
        ) : (
          <div className="rwb-logic-list">
            {overseasAnchors.map((anchor, idx) => (
              <div key={`${anchor.theme_slug}-${anchor.symbol}-${idx}`} className="rwb-logic-row">
                <div className="rwb-logic-row-main">
                  <div className="rwb-logic-row-head">
                    <strong>{anchor.name}</strong>
                    <span className="rwb-logic-mono rwb-logic-muted" style={{ fontSize: 'var(--text-xs)' }}>
                      {anchor.symbol}
                    </span>
                    {anchor.overseas_suppressed ? (
                      <Badge tone="danger" size="sm">海外压制 · overseas_suppressed</Badge>
                    ) : null}
                    {anchor.manual_only || anchor.status === 'manual_only' ? (
                      <Badge tone="warning" size="sm">manual_only · 手动维护</Badge>
                    ) : anchor.status === 'unavailable' ? (
                      <Badge tone="neutral" size="sm">行情暂不可用</Badge>
                    ) : (
                      <Badge tone="success" size="sm">{trendLabel(anchor.trend)}</Badge>
                    )}
                  </div>
                  {anchor.manual_only || anchor.status === 'manual_only' ? (
                    <p className="rwb-logic-row-desc">
                      人工趋势记录：{trendLabel(anchor.manual_trend || anchor.trend)}
                      {anchor.manual_note || anchor.reason ? ` · ${anchor.manual_note || anchor.reason}` : '（无自动数据源，严禁伪造行情）'}
                    </p>
                  ) : (
                    <div className="rwb-logic-row-meta">
                      <span className="rwb-logic-num">现价：{fmtNumber(anchor.price, 2)}</span>
                      <span
                        className={`rwb-logic-num ${
                          (anchor.change_pct ?? 0) > 0
                            ? 'rwb-logic-up'
                            : (anchor.change_pct ?? 0) < 0
                              ? 'rwb-logic-down'
                              : ''
                        }`}
                      >
                        涨跌：{fmtSignedPct(anchor.change_pct)}
                      </span>
                      {typeof anchor.drawdown_pct === 'number' ? (
                        <span className="rwb-logic-num">回撤：{fmtSignedPct(anchor.drawdown_pct)}</span>
                      ) : null}
                      {anchor.as_of ? <span className="rwb-logic-num">{anchor.as_of}</span> : null}
                      {anchor.reason ? <span>{anchor.reason}</span> : null}
                    </div>
                  )}
                </div>
                <div className="rwb-logic-row-actions">
                  {anchor.theme_slug ? (
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => onNavigate(`#/frameworks/themes/${encodeURIComponent(anchor.theme_slug)}?tab=data`)}
                    >
                      {anchor.theme_name || anchor.theme_slug}
                    </Button>
                  ) : null}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Channel 4: Watchlist Dual-Trigger Auto-Evaluation */}
      <section className="rwb-logic-radar-channel" data-radar-channel="watchlist_triggers">
        <div className="rwb-logic-radar-channel-head">
          <h4 className="rwb-logic-radar-channel-title">
            <ShellIcon name="zap" className="ui-icon" />
            <span>④ 观察池双触发自动巡检</span>
            <span className="rwb-logic-count">{watchlistTriggers.length}</span>
          </h4>
          {snapshot?.watchlist_triggers_note ? (
            <span className="rwb-logic-muted" style={{ fontSize: 'var(--text-xs)' }}>
              {snapshot.watchlist_triggers_note}
            </span>
          ) : null}
        </div>

        {watchlistTriggers.length === 0 ? (
          <p className="rwb-logic-row-desc">当前跨界观察池为空。在「标的库」中将潜伏标的设为观察池后，系统将自动巡检事件与放量双触发条件。</p>
        ) : (
          <div className="rwb-logic-list">
            {watchlistTriggers.map((item) => {
              const meta = triggerStatusMeta(item.trigger_status);
              return (
                <div key={item.entity_id} className="rwb-logic-row">
                  <div className="rwb-logic-row-main">
                    <div className="rwb-logic-row-head">
                      <Badge tone={meta.tone} size="sm">{meta.label}</Badge>
                      <button
                        type="button"
                        className="rwb-logic-link-btn"
                        onClick={() => onNavigate(`#/frameworks/entities/${encodeURIComponent(item.entity_id)}`)}
                      >
                        <strong>{item.name}</strong>
                        <span className="rwb-logic-mono rwb-logic-muted" style={{ fontSize: 'var(--text-xs)' }}>
                          {item.symbol}
                        </span>
                      </button>
                      <Badge tone={item.event_hit ? 'warning' : 'neutral'} size="sm">
                        {item.event_hit ? '事件已命中' : '事件未命中'}
                      </Badge>
                      <Badge tone={item.volume_hit ? 'warning' : 'neutral'} size="sm">
                        {item.volume_hit ? '放量已命中' : '放量未命中'}
                      </Badge>
                    </div>
                    <div className="rwb-logic-row-meta">
                      {item.theme_slug ? (
                        <button
                          type="button"
                          className="rwb-logic-link-btn"
                          onClick={() => onNavigate(`#/frameworks/themes/${encodeURIComponent(item.theme_slug!)}`)}
                        >
                          主线：{item.theme_name || item.theme_slug}
                        </button>
                      ) : null}
                      {item.event_detail ? <span>事件：{item.event_detail}</span> : null}
                      {item.volume_detail ? <span>量价：{item.volume_detail}</span> : null}
                      {typeof item.volume_ratio === 'number' ? (
                        <span className="rwb-logic-num">5D量比 {fmtNumber(item.volume_ratio, 2)}x</span>
                      ) : null}
                      {typeof item.change_pct === 'number' ? (
                        <span
                          className={`rwb-logic-num ${
                            item.change_pct > 0 ? 'rwb-logic-up' : item.change_pct < 0 ? 'rwb-logic-down' : ''
                          }`}
                        >
                          {fmtSignedPct(item.change_pct)}
                        </span>
                      ) : null}
                    </div>
                  </div>
                  <div className="rwb-logic-row-actions">
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => onNavigate(`#/frameworks/entities/${encodeURIComponent(item.entity_id)}`)}
                    >
                      查看档案
                    </Button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}
