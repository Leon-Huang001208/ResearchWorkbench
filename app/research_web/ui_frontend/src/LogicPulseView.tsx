import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import {
  Badge,
  Button,
  Field,
  GlassModal,
  RefreshButton,
  SegmentedControl,
  Select,
  StateView,
  StatusBanner,
  Tabs,
  notifyToast,
  type Tone,
} from './components';
import { ShellIcon } from './icons';
import { DataTable, type DataTableColumn, type DataTableRow } from './workspace-utils';
import { LogicRadarPanel } from './LogicRadarPanel';
import {
  createLogicEvent,
  daysUntilDate,
  fetchLogicPulse,
  fetchLogicSources,
  fmtSignedPct,
  recomputeLogicAttribution,
  updateLogicClaim,
  updateLogicEntity,
  updateLogicEvent,
} from './logic-api';
import {
  EVIDENCE_TIER_META,
  SOURCE_TYPE_LABELS,
  type ConflictGroup,
  type LogicPulseData,
  type LogicRadarSummary,
  type LogicSourceCredit,
  type LogicThemeSummary,
} from './logic-types';

export interface LogicPulseViewProps {
  refreshTick: number;
  themes: LogicThemeSummary[];
  onNavigate: (hash: string) => void;
  onOpenIntake: (opts?: { batchId?: string | null; themeSlug?: string | null; symbol?: string | null }) => void;
}

const EVENT_CATEGORY_LABELS: Record<string, string> = {
  policy: '政策监管',
  industry_supply: '供给与库存',
  earnings: '财报兑现',
  index_flow: '指数与资金',
  regulation: '合规条款',
  catalyst: '关键催化',
};

function severityMeta(sev: string): { tone: Tone; label: string } {
  if (sev === 'high' || sev === 'danger') return { tone: 'danger', label: '高优先' };
  if (sev === 'medium' || sev === 'warning') return { tone: 'warning', label: '中优先' };
  return { tone: 'neutral', label: '常规' };
}

export function LogicPulseView({
  refreshTick,
  themes,
  onNavigate,
  onOpenIntake,
}: LogicPulseViewProps) {
  const [data, setData] = useState<LogicPulseData | null>(null);
  const [sources, setSources] = useState<LogicSourceCredit[]>([]);
  const [radarSummary, setRadarSummary] = useState<LogicRadarSummary | null>(null);
  const [activeTab, setActiveTab] = useState<'queue' | 'radar'>(() => {
    if (typeof window !== 'undefined' && window.location?.hash?.includes('tab=radar')) {
      return 'radar';
    }
    return 'queue';
  });
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [recomputingAttr, setRecomputingAttr] = useState(false);
  const [error, setError] = useState('');
  const [busyId, setBusyId] = useState<string | null>(null);

  // Conflict inline resolution state
  const [resolvingGroupId, setResolvingGroupId] = useState<string | null>(null);
  const [resolutionWinner, setResolutionWinner] = useState<'bullish' | 'bearish' | 'neutral'>('bearish');
  const [resolutionNote, setResolutionNote] = useState('');

  // Timeline filter & Add event modal
  const [horizonFilter, setHorizonFilter] = useState<'all' | '30' | '90'>('90');
  const [eventModalOpen, setEventModalOpen] = useState(false);
  const [eventTitle, setEventTitle] = useState('');
  const [eventDate, setEventDate] = useState('');
  const [eventThemeSlug, setEventThemeSlug] = useState('');
  const [eventSymbol, setEventSymbol] = useState('');
  const [eventSeverity, setEventSeverity] = useState<'high' | 'medium' | 'low'>('high');
  const [eventCategory, setEventCategory] = useState('industry_supply');
  const [eventSummary, setEventSummary] = useState('');
  const [eventSubmitting, setEventSubmitting] = useState(false);

  const loadPulse = useCallback(async (signal?: AbortSignal, isManual = false) => {
    if (isManual) setRefreshing(true);
    else if (!data) setLoading(true);
    setError('');
    try {
      const [next, sourcesRes] = await Promise.all([
        fetchLogicPulse(signal),
        fetchLogicSources(signal).catch(() => ({ items: [] as LogicSourceCredit[] })),
      ]);
      setData(next);
      setSources(sourcesRes.items);
      if (next.radar_summary) {
        setRadarSummary(next.radar_summary);
      }
    } catch (err: unknown) {
      if (err && typeof err === 'object' && 'name' in err && (err as { name?: string }).name === 'AbortError') {
        return;
      }
      setError(err instanceof Error ? err.message : '加载今日裁决失败');
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [data]);

  const handleRecomputeAttribution = async () => {
    setRecomputingAttr(true);
    try {
      const res = await recomputeLogicAttribution();
      notifyToast(
        `归因重算完成：更新 ${res.links_updated} 条持仓链路与 ${res.sources_updated} 个信源信用`,
        { tone: 'success' },
      );
      await loadPulse(undefined, true);
    } catch (err: unknown) {
      notifyToast(err instanceof Error ? err.message : '归因重算失败', { tone: 'error' });
    } finally {
      setRecomputingAttr(false);
    }
  };

  useEffect(() => {
    const controller = new AbortController();
    void loadPulse(controller.signal, Boolean(data));
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refreshTick]);

  const handleVerdictClaim = async (claimId: string, status: 'supported' | 'refuted') => {
    setBusyId(claimId);
    try {
      await updateLogicClaim(claimId, { status });
      notifyToast(status === 'supported' ? '已标记为兑现' : '已标记为证伪', { tone: 'success' });
      await loadPulse(undefined, true);
    } catch (err: unknown) {
      notifyToast(err instanceof Error ? err.message : '状态更新失败', { tone: 'error' });
    } finally {
      setBusyId(null);
    }
  };

  const handleResolveConflict = async (group: ConflictGroup) => {
    const allClaims = [...(group.bullish_claims || []), ...(group.bearish_claims || []), ...(group.other_claims || [])];
    if (allClaims.length === 0) return;
    if (!resolutionNote.trim()) {
      notifyToast('请填写裁决理由后再提交', { tone: 'warning' });
      return;
    }
    setBusyId(group.conflict_group_id);
    try {
      for (const claim of allClaims) {
        const nextStatus =
          resolutionWinner === 'neutral'
            ? undefined
            : claim.stance === resolutionWinner
              ? 'supported'
              : 'refuted';
        await updateLogicClaim(claim.id, {
          conflict_resolved: true,
          resolution_note: resolutionNote.trim(),
          ...(nextStatus ? { status: nextStatus } : {}),
        });
      }
      setResolvingGroupId(null);
      setResolutionNote('');
      notifyToast('跨源冲突已完成裁决并留痕', { tone: 'success' });
      await loadPulse(undefined, true);
    } catch (err: unknown) {
      notifyToast(err instanceof Error ? err.message : '裁决提交失败', { tone: 'error' });
    } finally {
      setBusyId(null);
    }
  };

  const handlePromoteWatchlist = async (entityId: string) => {
    setBusyId(entityId);
    try {
      await updateLogicEntity(entityId, { lifecycle_stage: 'tracking' });
      notifyToast('已晋升至「在研跟踪」，原笔记与证据完整保留', { tone: 'success' });
      await loadPulse(undefined, true);
    } catch (err: unknown) {
      notifyToast(err instanceof Error ? err.message : '晋升失败', { tone: 'error' });
    } finally {
      setBusyId(null);
    }
  };

  const handleEventStatus = async (eventId: string, status: 'triggered' | 'passed') => {
    setBusyId(eventId);
    try {
      await updateLogicEvent(eventId, { status });
      notifyToast(status === 'triggered' ? '已标记为已触发' : '已归档为已过去', { tone: 'success' });
      await loadPulse(undefined, true);
    } catch (err: unknown) {
      notifyToast(err instanceof Error ? err.message : '更新事件状态失败', { tone: 'error' });
    } finally {
      setBusyId(null);
    }
  };

  const handleCreateEvent = async (e: FormEvent) => {
    e.preventDefault();
    if (!eventTitle.trim() || !eventDate.trim()) {
      notifyToast('请填写事件标题与日期', { tone: 'warning' });
      return;
    }
    setEventSubmitting(true);
    try {
      await createLogicEvent({
        title: eventTitle.trim(),
        event_date: eventDate.trim(),
        theme_slug: eventThemeSlug || null,
        symbol: eventSymbol.trim() ? eventSymbol.trim().toUpperCase() : null,
        severity: eventSeverity,
        category: eventCategory,
        summary: eventSummary.trim(),
      });
      setEventModalOpen(false);
      setEventTitle('');
      setEventDate('');
      setEventThemeSlug('');
      setEventSymbol('');
      setEventSummary('');
      notifyToast('已添加硬事件验证窗口', { tone: 'success' });
      await loadPulse(undefined, true);
    } catch (err: unknown) {
      notifyToast(err instanceof Error ? err.message : '新增事件窗失败', { tone: 'error' });
    } finally {
      setEventSubmitting(false);
    }
  };

  const filteredEvents = useMemo(() => {
    const all = data?.event_windows || [];
    if (horizonFilter === 'all') return all;
    const limit = horizonFilter === '30' ? 30 : 90;
    return all.filter((ev) => {
      const days = daysUntilDate(ev.event_date);
      if (days === null) return true;
      return days >= -14 && days <= limit;
    });
  }, [data?.event_windows, horizonFilter]);

  if (loading && !data) {
    return <StateView variant="loading" layout="feed" title="正在汇总今日裁决台" />;
  }

  const kpis = data?.kpis || {
    overdue_count: 0,
    conflict_count: 0,
    watchlist_triggered_count: 0,
    pending_intake_count: 0,
    upcoming_events_count: 0,
  };
  const overdueItems = data?.overdue_and_redflags || [];
  const conflicts = data?.conflicts || [];
  const watchlistAlerts = data?.watchlist_alerts || [];
  const pendingIntakes = data?.pending_intakes || [];
  const queueSignalCount =
    overdueItems.length + conflicts.length + watchlistAlerts.length + pendingIntakes.length;
  const radarSignalCount =
    radarSummary?.total_alerts ?? data?.radar_summary?.total_alerts ?? kpis.radar_alert_count ?? 0;

  const sourceCols: DataTableColumn[] = [
    { key: 'name', label: '来源', align: 'left' },
    { key: 'type', label: '类型', align: 'left' },
    { key: 'intakes', label: '总拆解', align: 'right' },
    { key: 'mismatch', label: 'L0 注水次数', align: 'right' },
    { key: 'record', label: '兑现 vs 证伪', align: 'right' },
    { key: 'alpha', label: '60D 相对主线 Alpha', align: 'right' },
  ];

  const sourceRows: DataTableRow[] = sources.map((src) => {
    const decided = src.claims_supported + src.claims_refuted;
    const winRate =
      typeof src.win_rate_pct === 'number'
        ? src.win_rate_pct
        : decided > 0
          ? (src.claims_supported / decided) * 100
          : null;
    const alphaVal = src.avg_alpha_60d_pct;
    return {
      id: src.id,
      cells: {
        name: <strong>{src.name}</strong>,
        type: (
          <Badge tone="neutral" size="sm">
            {SOURCE_TYPE_LABELS[src.source_type] || src.source_type || '未分类'}
          </Badge>
        ),
        intakes: <span className="rwb-logic-num">{src.total_intakes}</span>,
        mismatch: (
          <span className={`rwb-logic-num ${src.l0_mismatch_count > 0 ? 'rwb-logic-danger' : ''}`}>
            {src.l0_mismatch_count}
          </span>
        ),
        record: (
          <span className="rwb-logic-num">
            {src.claims_supported} / {src.claims_refuted}
            {winRate !== null ? ` (${winRate.toFixed(0)}%)` : ''}
          </span>
        ),
        alpha: (
          <span
            className={`rwb-logic-num ${
              typeof alphaVal === 'number'
                ? alphaVal > 0
                  ? 'rwb-logic-up'
                  : alphaVal < 0
                    ? 'rwb-logic-down'
                    : ''
                : 'rwb-logic-muted'
            }`}
          >
            {fmtSignedPct(alphaVal)}
          </span>
        ),
      },
    };
  });

  const queuePanel = (
    <div className="rwb-logic-section-stack" style={{ paddingTop: 'var(--space-3)' }}>
      {/* Flat Hairline KPI Strip — strictly NO vertical dividers */}
      <section className="rwb-logic-kpi-strip" aria-label="今日裁决关键指标">
        <div className="rwb-logic-kpi-item">
          <span className="rwb-logic-kpi-label">证伪到期 & 排雷红灯</span>
          <span className={`rwb-logic-kpi-value rwb-logic-num ${overdueItems.length > 0 ? 'rwb-logic-danger' : ''}`}>
            {kpis.overdue_count + (kpis.redflag_count ?? 0) || overdueItems.length}
          </span>
          <span className="rwb-logic-kpi-meta">需优先核验或拦截</span>
        </div>
        <div className="rwb-logic-kpi-item">
          <span className="rwb-logic-kpi-label">未决跨源观点冲突</span>
          <span className={`rwb-logic-kpi-value rwb-logic-num ${conflicts.length > 0 ? 'rwb-logic-warning' : ''}`}>
            {kpis.conflict_count ?? conflicts.length}
          </span>
          <span className="rwb-logic-kpi-meta">同标的多空分歧待裁决</span>
        </div>
        <div className="rwb-logic-kpi-item">
          <span className="rwb-logic-kpi-label">观察池唤醒 & 锚异动</span>
          <span className="rwb-logic-kpi-value rwb-logic-num">
            {kpis.watchlist_triggered_count ?? watchlistAlerts.length}
          </span>
          <span className="rwb-logic-kpi-meta">双触发唤醒与海外前瞻</span>
        </div>
        <div className="rwb-logic-kpi-item">
          <span className="rwb-logic-kpi-label">待审核拆解批次</span>
          <span className="rwb-logic-kpi-value rwb-logic-num">
            {kpis.pending_intake_count ?? pendingIntakes.length}
          </span>
          <span className="rwb-logic-kpi-meta">已完成 L0 撞库待落库</span>
        </div>
        <div className="rwb-logic-kpi-item">
          <span className="rwb-logic-kpi-label">90 日硬事件窗口</span>
          <span className="rwb-logic-kpi-value rwb-logic-num">
            {kpis.upcoming_events_count ?? filteredEvents.length}
          </span>
          <span className="rwb-logic-kpi-meta">
            <RefreshButton label="同步" loading={refreshing} onClick={() => { void loadPulse(undefined, true); }} />
          </span>
        </div>
      </section>

      {/* Section 1: Overdue Claims & Forensic Redflags */}
      <details className="rwb-logic-details" open>
        <summary>
          <span className="rwb-logic-details-title">
            <ShellIcon name="warning" className="ui-icon" />
            <span>证伪到期 & 排雷变动</span>
            <span className="rwb-logic-count">{overdueItems.length}</span>
          </span>
          <span className="rwb-logic-details-chevron" aria-hidden="true">
            <ShellIcon name="chevronDown" className="ui-icon" />
          </span>
        </summary>
        <div className="rwb-logic-details-body">
          {overdueItems.length === 0 ? (
            <p className="rwb-logic-row-desc">当前无逾期证伪项或新增排雷红灯。</p>
          ) : (
            <div className="rwb-logic-list">
              {overdueItems.map((item) => (
                <div key={item.id} className="rwb-logic-row">
                  <div className="rwb-logic-row-main">
                    <div className="rwb-logic-row-head">
                      <Badge tone={item.severity === 'danger' ? 'danger' : 'warning'} size="sm">
                        {item.kind === 'pit_veto'
                          ? 'PIT 一票否决'
                          : item.kind === 'hard_clause'
                            ? '硬条款红线'
                            : item.kind === 'layer2_redflag'
                              ? '二层排雷红灯'
                              : '证伪到期'}
                      </Badge>
                      {item.evidence_tier ? (
                        <Badge tone={EVIDENCE_TIER_META[item.evidence_tier]?.tone || 'neutral'} size="sm">
                          {EVIDENCE_TIER_META[item.evidence_tier]?.label || item.evidence_tier}
                        </Badge>
                      ) : null}
                      <h4 className="rwb-logic-row-title rwb-logic-ellipsis" data-tooltip={item.title}>
                        {item.title}
                      </h4>
                    </div>
                    {item.detail || item.subtitle ? (
                      <p className="rwb-logic-row-desc">{item.detail || item.subtitle}</p>
                    ) : null}
                    <div className="rwb-logic-row-meta">
                      {item.target_name || item.symbol ? (
                        <span>归属：{item.target_name || item.symbol}</span>
                      ) : null}
                      {item.verify_deadline ? (
                        <span className="rwb-logic-num">截止：{item.verify_deadline}</span>
                      ) : null}
                    </div>
                  </div>
                  <div className="rwb-logic-row-actions">
                    {item.claim_id ? (
                      <>
                        <Button
                          variant="ghost"
                          size="sm"
                          disabled={busyId === item.claim_id}
                          onClick={() => { void handleVerdictClaim(item.claim_id!, 'supported'); }}
                        >
                          兑现
                        </Button>
                        <Button
                          variant="danger"
                          size="sm"
                          disabled={busyId === item.claim_id}
                          onClick={() => { void handleVerdictClaim(item.claim_id!, 'refuted'); }}
                        >
                          证伪
                        </Button>
                      </>
                    ) : null}
                    {item.target_kind && item.target_id ? (
                      <Button
                        variant="secondary"
                        size="sm"
                        onClick={() =>
                          onNavigate(
                            item.target_kind === 'theme'
                              ? `#/frameworks/themes/${encodeURIComponent(item.target_id!)}`
                              : `#/frameworks/entities/${encodeURIComponent(item.target_id!)}`,
                          )
                        }
                      >
                        查看
                      </Button>
                    ) : null}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </details>

      {/* Section 2: Cross-Source Viewpoint Conflicts */}
      <details className="rwb-logic-details" open>
        <summary>
          <span className="rwb-logic-details-title">
            <ShellIcon name="network" className="ui-icon" />
            <span>跨源观点冲突</span>
            <span className="rwb-logic-count">{conflicts.length}</span>
          </span>
          <span className="rwb-logic-details-chevron" aria-hidden="true">
            <ShellIcon name="chevronDown" className="ui-icon" />
          </span>
        </summary>
        <div className="rwb-logic-details-body">
          {conflicts.length === 0 ? (
            <p className="rwb-logic-row-desc">暂无未裁决的跨源/同所多空打架记录。</p>
          ) : (
            conflicts.map((group) => {
              const isResolving = resolvingGroupId === group.conflict_group_id;
              return (
                <article key={group.conflict_group_id} className="rwb-logic-conflict-card">
                  <div className="rwb-logic-conflict-head">
                    <div className="rwb-logic-row-head">
                      <Badge tone="warning" size="sm">立场对立</Badge>
                      <strong>{group.target_name || group.target_symbol || group.target_id}</strong>
                    </div>
                    <div className="rwb-logic-inline-actions">
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() =>
                          onNavigate(
                            group.target_kind === 'theme'
                              ? `#/frameworks/themes/${encodeURIComponent(group.target_id)}`
                              : `#/frameworks/entities/${encodeURIComponent(group.target_id)}`,
                          )
                        }
                      >
                        查看详情
                      </Button>
                      <Button
                        variant="primary"
                        size="sm"
                        onClick={() => {
                          if (isResolving) {
                            setResolvingGroupId(null);
                          } else {
                            setResolvingGroupId(group.conflict_group_id);
                            setResolutionWinner('bearish');
                            setResolutionNote('');
                          }
                        }}
                      >
                        {isResolving ? '取消' : '裁决'}
                      </Button>
                    </div>
                  </div>

                  <div className="rwb-logic-conflict-cols">
                    <div className="rwb-logic-conflict-side">
                      <Badge tone="success" size="sm">看多阵营 ({group.bullish_claims.length})</Badge>
                      {group.bullish_claims.map((claim) => (
                        <div key={claim.id} className="rwb-logic-conflict-claim">
                          <strong style={{ fontSize: 'var(--text-sm)' }}>{claim.title}</strong>
                          {claim.body ? <p className="rwb-logic-row-desc">{claim.body}</p> : null}
                          <div className="rwb-logic-row-meta">
                            <span>{claim.source_label || '未注明信源'}</span>
                            <span>{claim.source_date || '--'}</span>
                            <Badge tone={EVIDENCE_TIER_META[claim.evidence_tier]?.tone || 'neutral'} size="sm">
                              {claim.evidence_tier}
                            </Badge>
                          </div>
                        </div>
                      ))}
                    </div>

                    <div className="rwb-logic-conflict-side">
                      <Badge tone="danger" size="sm">看空/质疑阵营 ({group.bearish_claims.length})</Badge>
                      {group.bearish_claims.map((claim) => (
                        <div key={claim.id} className="rwb-logic-conflict-claim">
                          <strong style={{ fontSize: 'var(--text-sm)' }}>{claim.title}</strong>
                          {claim.body ? <p className="rwb-logic-row-desc">{claim.body}</p> : null}
                          <div className="rwb-logic-row-meta">
                            <span>{claim.source_label || '未注明信源'}</span>
                            <span>{claim.source_date || '--'}</span>
                            <Badge tone={EVIDENCE_TIER_META[claim.evidence_tier]?.tone || 'neutral'} size="sm">
                              {claim.evidence_tier}
                            </Badge>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>

                  {isResolving ? (
                    <div className="rwb-logic-form-grid">
                      <Field label="采信立场">
                        {(attrs) => (
                          <Select
                            {...attrs}
                            value={resolutionWinner}
                            onChange={(e) => setResolutionWinner(e.target.value as 'bullish' | 'bearish' | 'neutral')}
                          >
                            <option value="bearish">采信看空/质疑方（看多方标为证伪）</option>
                            <option value="bullish">采信看多方（看空方标为证伪）</option>
                            <option value="neutral">暂存观察（仅记录裁决意见并归档冲突）</option>
                          </Select>
                        )}
                      </Field>
                      <Field label="裁决理由与硬证据" required className="rwb-logic-form-full">
                        {(attrs) => (
                          <input
                            {...attrs}
                            type="text"
                            className="rwb-logic-input"
                            placeholder="简述为何采信该方观点及对应 L0/L1 依据…"
                            value={resolutionNote}
                            onChange={(e) => setResolutionNote(e.target.value)}
                          />
                        )}
                      </Field>
                      <div className="rwb-logic-form-full rwb-logic-modal-actions">
                        <Button
                          variant="primary"
                          size="sm"
                          pending={busyId === group.conflict_group_id}
                          onClick={() => { void handleResolveConflict(group); }}
                        >
                          提交裁决
                        </Button>
                      </div>
                    </div>
                  ) : null}
                </article>
              );
            })
          )}
        </div>
      </details>

      {/* Section 3: Watchlist Triggers & Global Anchor Alerts */}
      <details className="rwb-logic-details" open>
        <summary>
          <span className="rwb-logic-details-title">
            <ShellIcon name="radar" className="ui-icon" />
            <span>观察池唤醒 & 全球锚异动</span>
            <span className="rwb-logic-count">{watchlistAlerts.length}</span>
          </span>
          <span className="rwb-logic-details-chevron" aria-hidden="true">
            <ShellIcon name="chevronDown" className="ui-icon" />
          </span>
        </summary>
        <div className="rwb-logic-details-body">
          {watchlistAlerts.length === 0 ? (
            <p className="rwb-logic-row-desc">暂无已唤醒观察池标的或显著海外前瞻锚异动。</p>
          ) : (
            <div className="rwb-logic-list">
              {watchlistAlerts.map((alert) => (
                <div key={alert.id} className="rwb-logic-row">
                  <div className="rwb-logic-row-main">
                    <div className="rwb-logic-row-head">
                      <Badge tone={alert.kind === 'watchlist_triggered' ? 'warning' : 'info'} size="sm">
                        {alert.kind === 'watchlist_triggered' ? '观察池唤醒' : '全球锚异动'}
                      </Badge>
                      {alert.manual_only ? <Badge tone="neutral" size="sm">手动更新</Badge> : null}
                      <h4 className="rwb-logic-row-title">{alert.title}</h4>
                      {typeof alert.change_pct === 'number' ? (
                        <span
                          className={`rwb-logic-num ${
                            alert.change_pct > 0 ? 'rwb-logic-up' : alert.change_pct < 0 ? 'rwb-logic-down' : ''
                          }`}
                        >
                          {fmtSignedPct(alert.change_pct)}
                        </span>
                      ) : null}
                    </div>
                    {alert.subtitle ? <p className="rwb-logic-row-desc">{alert.subtitle}</p> : null}
                    {alert.event_trigger || alert.volume_trigger ? (
                      <div className="rwb-logic-row-meta">
                        {alert.event_trigger ? <span>事件触发：{alert.event_trigger}</span> : null}
                        {alert.volume_trigger ? <span>量价触发：{alert.volume_trigger}</span> : null}
                      </div>
                    ) : null}
                  </div>
                  <div className="rwb-logic-row-actions">
                    {alert.kind === 'watchlist_triggered' && alert.entity_id ? (
                      <Button
                        variant="primary"
                        size="sm"
                        pending={busyId === alert.entity_id}
                        onClick={() => { void handlePromoteWatchlist(alert.entity_id!); }}
                      >
                        晋升在研
                      </Button>
                    ) : null}
                    {alert.entity_id ? (
                      <Button
                        variant="secondary"
                        size="sm"
                        onClick={() => onNavigate(`#/frameworks/entities/${encodeURIComponent(alert.entity_id!)}`)}
                      >
                        档案
                      </Button>
                    ) : alert.theme_slug ? (
                      <Button
                        variant="secondary"
                        size="sm"
                        onClick={() => onNavigate(`#/frameworks/themes/${encodeURIComponent(alert.theme_slug!)}`)}
                      >
                        主线
                      </Button>
                    ) : null}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </details>

      {/* Section 4: Pending Intake Review Queue */}
      <details className="rwb-logic-details" open>
        <summary>
          <span className="rwb-logic-details-title">
            <ShellIcon name="upload" className="ui-icon" />
            <span>待审核拆解队列</span>
            <span className="rwb-logic-count">{pendingIntakes.length}</span>
          </span>
          <span className="rwb-logic-details-chevron" aria-hidden="true">
            <ShellIcon name="chevronDown" className="ui-icon" />
          </span>
        </summary>
        <div className="rwb-logic-details-body">
          {pendingIntakes.length === 0 ? (
            <div className="rwb-logic-row">
              <p className="rwb-logic-row-desc">暂无待审核投料批次。随时点击右上角「+ 投料拆解」导入 PPT / PDF / 纪要。</p>
              <Button variant="secondary" size="sm" onClick={() => onOpenIntake()}>
                投料拆解
              </Button>
            </div>
          ) : (
            <div className="rwb-logic-list">
              {pendingIntakes.map((batch) => {
                const l0DangerCount = (batch.l0_crosscheck || []).filter((r) => r.severity === 'danger').length;
                const conflictCount = (batch.detected_conflicts || []).length;
                return (
                  <div key={batch.id} className="rwb-logic-row">
                    <div className="rwb-logic-row-main">
                      <div className="rwb-logic-row-head">
                        <h4 className="rwb-logic-row-title rwb-logic-ellipsis" data-tooltip={batch.title}>
                          {batch.title}
                        </h4>
                        {l0DangerCount > 0 ? (
                          <Badge tone="danger" size="sm">L0 偏差 {l0DangerCount}</Badge>
                        ) : null}
                        {batch.version_diff?.fake_undervaluation_flag ? (
                          <Badge tone="danger" size="sm">假低估预警</Badge>
                        ) : null}
                        {conflictCount > 0 ? (
                          <Badge tone="warning" size="sm">冲突 {conflictCount}</Badge>
                        ) : null}
                      </div>
                      <div className="rwb-logic-row-meta">
                        <span>信源：{batch.source_label || '未注明'}</span>
                        {batch.target_symbol ? <span>标的：{batch.target_symbol}</span> : null}
                        {batch.doc_date ? <span className="rwb-logic-num">{batch.doc_date}</span> : null}
                        <span className="rwb-logic-num">候选 {(batch.proposed_items || []).length} 条</span>
                      </div>
                    </div>
                    <div className="rwb-logic-row-actions">
                      <Button
                        variant="primary"
                        size="sm"
                        onClick={() => onOpenIntake({ batchId: batch.id })}
                      >
                        审阅落库
                      </Button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </details>

      {/* Collapsible Hairline Source Credit Ledger */}
      <details className="rwb-logic-details" data-logic-source-credits="true">
        <summary>
          <span className="rwb-logic-details-title">
            <ShellIcon name="listChecks" className="ui-icon" />
            <span>信源兑现信用账本</span>
            <span className="rwb-logic-count">{sources.length}</span>
          </span>
          <span className="rwb-logic-details-chevron" aria-hidden="true">
            <ShellIcon name="chevronDown" className="ui-icon" />
          </span>
        </summary>
        <div className="rwb-logic-details-body">
          <div className="rwb-logic-source-toolbar">
            <span className="rwb-logic-row-desc">
              追踪各研究团队的 L0 事实注水次数、命题兑现率与 60D 相对主线超额 Alpha。
            </span>
            <Button
              variant="secondary"
              size="sm"
              pending={recomputingAttr}
              data-logic-recompute-attribution="true"
              onClick={() => { void handleRecomputeAttribution(); }}
            >
              <ShellIcon name="refresh" className="ui-icon" />
              重算归因
            </Button>
          </div>
          <DataTable
            ariaLabel="信源兑现信用账本"
            columns={sourceCols}
            rows={sourceRows}
            dense
            emptyTitle="暂无信源信用记录"
            emptyText="持续投料拆解并完成命题裁决或持仓归因后，系统将自动累计各信源的 L0 注水与 60D Alpha 记录。"
          />
        </div>
      </details>

      {/* Section 5: 30-90 Day Hard Event & Deadline Timeline */}
      <section className="rwb-logic-section-stack" aria-label="硬事件与证伪截止时间轴">
        <div className="rwb-logic-toolbar">
          <div className="rwb-logic-toolbar-group">
            <ShellIcon name="calendarClock" className="ui-icon" />
            <h3 style={{ margin: 0, fontSize: 'var(--text-base)', fontWeight: 'var(--weight-semibold)' }}>
              硬事件与证伪截止时间轴
            </h3>
            <span className="rwb-logic-count">{filteredEvents.length}</span>
          </div>
          <div className="rwb-logic-toolbar-group">
            <SegmentedControl
              label="时间窗口筛选"
              hideLegend
              size="sm"
              value={horizonFilter}
              options={[
                { value: '30', label: '30 天内' },
                { value: '90', label: '90 天内' },
                { value: 'all', label: '全部窗口' },
              ]}
              onChange={(val) => setHorizonFilter(val as 'all' | '30' | '90')}
            />
            <Button variant="primary" size="sm" onClick={() => setEventModalOpen(true)}>
              <ShellIcon name="plus" className="ui-icon" />
              新增事件窗
            </Button>
          </div>
        </div>

        {filteredEvents.length === 0 ? (
          <StateView variant="empty" title="当前窗口暂无硬事件">
            <p>可点击「新增事件窗」录入产业供给窗口、财报兑现日、指数入通或监管期限。</p>
          </StateView>
        ) : (
          <div className="rwb-logic-list">
            {filteredEvents.map((ev) => {
              const days = daysUntilDate(ev.event_date);
              const sev = severityMeta(ev.severity);
              return (
                <div key={ev.id} className="rwb-logic-timeline-row">
                  <div className="rwb-logic-num">
                    <strong>{ev.event_date}</strong>
                    <div className="rwb-logic-muted" style={{ fontSize: 'var(--text-xs)' }}>
                      {days === null ? '--' : days === 0 ? '今日到期' : days > 0 ? `${days} 天后` : `已过 ${Math.abs(days)} 天`}
                    </div>
                  </div>
                  <div className="rwb-logic-row-main">
                    <div className="rwb-logic-row-head">
                      <Badge tone={sev.tone} size="sm">{sev.label}</Badge>
                      <Badge tone="neutral" size="sm">{EVENT_CATEGORY_LABELS[ev.category] || ev.category}</Badge>
                      <span className="rwb-logic-row-title">{ev.title}</span>
                    </div>
                    {ev.summary ? <p className="rwb-logic-row-desc">{ev.summary}</p> : null}
                    <div className="rwb-logic-row-meta">
                      {ev.theme_slug ? (
                        <button
                          type="button"
                          className="rwb-logic-link-btn"
                          onClick={() => onNavigate(`#/frameworks/themes/${encodeURIComponent(ev.theme_slug!)}`)}
                        >
                          主线：{ev.theme_name || ev.theme_slug}
                        </button>
                      ) : null}
                      {ev.symbol ? (
                        <button
                          type="button"
                          className="rwb-logic-link-btn"
                          onClick={() => onNavigate(`#/frameworks/entities/${encodeURIComponent(ev.symbol!)}`)}
                        >
                          标的：{ev.symbol}
                        </button>
                      ) : null}
                    </div>
                  </div>
                  <div className="rwb-logic-row-actions">
                    {ev.status === 'upcoming' ? (
                      <>
                        <Button
                          variant="ghost"
                          size="sm"
                          disabled={busyId === ev.id}
                          onClick={() => { void handleEventStatus(ev.id, 'triggered'); }}
                        >
                          触发
                        </Button>
                        <Button
                          variant="ghost"
                          size="sm"
                          disabled={busyId === ev.id}
                          onClick={() => { void handleEventStatus(ev.id, 'passed'); }}
                        >
                          归档
                        </Button>
                      </>
                    ) : (
                      <Badge tone={ev.status === 'triggered' ? 'warning' : 'neutral'} size="sm">
                        {ev.status === 'triggered' ? '已触发' : '已过去'}
                      </Badge>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );

  return (
    <div className="rwb-logic-section-stack" data-logic-pulse-view="true">
      {error ? (
        <StatusBanner
          tone="danger"
          title="今日裁决刷新异常"
          actions={<Button variant="ghost" size="sm" onClick={() => { void loadPulse(undefined, true); }}>重试</Button>}
        >
          {error}
        </StatusBanner>
      ) : null}

      <Tabs
        label="今日裁决视图切换"
        gliding
        value={activeTab}
        onChange={(next) => setActiveTab(next as 'queue' | 'radar')}
        items={[
          {
            value: 'queue',
            label: '裁决队列',
            badge: queueSignalCount,
            panel: queuePanel,
          },
          {
            value: 'radar',
            label: '四源共识雷达',
            badge: radarSignalCount,
            panel: (
              <div style={{ paddingTop: 'var(--space-3)' }}>
                <LogicRadarPanel
                  refreshTick={refreshTick}
                  onNavigate={onNavigate}
                  onSummaryLoaded={setRadarSummary}
                />
              </div>
            ),
          },
        ]}
      />

      {/* Add Event Window Modal */}
      <GlassModal
        title="新增硬事件 / 验证时间窗"
        open={eventModalOpen}
        onClose={() => setEventModalOpen(false)}
        size="md"
        footer={
          <div className="rwb-logic-modal-actions">
            <Button variant="ghost" size="sm" onClick={() => setEventModalOpen(false)} disabled={eventSubmitting}>
              取消
            </Button>
            <Button
              variant="primary"
              size="sm"
              pending={eventSubmitting}
              onClick={(e) => { void handleCreateEvent(e as unknown as FormEvent); }}
            >
              保存
            </Button>
          </div>
        }
      >
        <form className="rwb-logic-form-grid" onSubmit={(e) => { void handleCreateEvent(e); }}>
          <Field label="事件标题" required className="rwb-logic-form-full">
            {(attrs) => (
              <input
                {...attrs}
                type="text"
                className="rwb-logic-input"
                placeholder="如：存储模组厂 800 亿存货抛售窗口 / 24 只硬科技入通"
                value={eventTitle}
                onChange={(e) => setEventTitle(e.target.value)}
              />
            )}
          </Field>
          <Field label="关键日期" required>
            {(attrs) => (
              <input
                {...attrs}
                type="date"
                className="rwb-logic-input"
                value={eventDate}
                onChange={(e) => setEventDate(e.target.value)}
              />
            )}
          </Field>
          <Field label="优先级">
            {(attrs) => (
              <Select
                {...attrs}
                value={eventSeverity}
                onChange={(e) => setEventSeverity(e.target.value as 'high' | 'medium' | 'low')}
              >
                <option value="high">高优先（强制关注）</option>
                <option value="medium">中优先</option>
                <option value="low">常规跟踪</option>
              </Select>
            )}
          </Field>
          <Field label="事件类别">
            {(attrs) => (
              <Select
                {...attrs}
                value={eventCategory}
                onChange={(e) => setEventCategory(e.target.value)}
              >
                {Object.entries(EVENT_CATEGORY_LABELS).map(([k, label]) => (
                  <option key={k} value={k}>{label}</option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="关联主线（可选）">
            {(attrs) => (
              <Select
                {...attrs}
                value={eventThemeSlug}
                onChange={(e) => setEventThemeSlug(e.target.value)}
              >
                <option value="">不限主线</option>
                {themes.map((t) => (
                  <option key={t.slug} value={t.slug}>{t.name}</option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="关联标的（可选）">
            {(attrs) => (
              <input
                {...attrs}
                type="text"
                className="rwb-logic-input"
                placeholder="如 002290.SZ"
                value={eventSymbol}
                onChange={(e) => setEventSymbol(e.target.value)}
              />
            )}
          </Field>
          <Field label="验证观察要点" className="rwb-logic-form-full">
            {(attrs) => (
              <textarea
                {...attrs}
                className="rwb-logic-textarea"
                rows={3}
                placeholder="到期时需核对的具体指标、公告或价格信号…"
                value={eventSummary}
                onChange={(e) => setEventSummary(e.target.value)}
              />
            )}
          </Field>
        </form>
      </GlassModal>
    </div>
  );
}
