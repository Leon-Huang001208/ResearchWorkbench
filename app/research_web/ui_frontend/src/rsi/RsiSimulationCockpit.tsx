import { useMemo } from 'react';
import { Badge, Button, StateView, StatusBanner } from '../components';
import { ShellIcon } from '../icons';
import { simulationRuns, usableEntries, type Entry, type Gap, type Snapshot } from '../rsi-model';
import { stageUrl } from '../rsi-navigation';
import '../styles/rsi-workbench-m5m7.css';

export interface RsiSimulationCockpitProps {
  snapshot: Snapshot;
  controlsUrl?: string;
  onRefresh?: () => void;
}

export interface FreezeConditionItem {
  key: 'duration' | 'required_events' | 'risk_limits' | 'approved_version';
  label: string;
  satisfied: boolean;
  summary: string;
  detail: string;
  progressRatio?: number;
}

export interface StageStepStatus {
  kind: 'signal' | 'order' | 'fill' | 'settle';
  label: string;
  state: 'done' | 'pending' | 'warning' | 'blocked';
  timestamp: string;
  detail: string;
}

export interface MonthlyTimelineCard {
  key: string;
  observationMonth: string;
  strategyMonth: string;
  stages: StageStepStatus[];
  reconciled: boolean | null;
  extraNotes: string[];
}

export interface SimulationRunTimeline {
  runId: string;
  account: string;
  state: string;
  isSample: boolean;
  observationComplete: boolean;
  sampleComplete: boolean;
  startedAt: string;
  expiresAt: string;
  durationDays: number | null;
  elapsedDays: number | null;
  missingPeriods: string[];
  missingReconciliationDays: number | null;
  missingEvents: string[];
  reconciled: boolean;
  pendingOrders: string[];
  credentialInterrupted: boolean;
  reconcileMismatch: boolean;
  months: MonthlyTimelineCard[];
  gaps: Gap[];
}

interface RawSimResult {
  status?: string;
  gaps?: Gap[];
  decision?: string;
  state?: string;
  account?: { id?: string } | string;
  version?: string;
  duration?: number;
  elapsed_days?: number;
  required_events?: string[];
  missing_events?: string[];
  missing_periods?: string[];
  missing_days?: number;
  limits?: { max_order_value?: number };
  expires_at?: string;
  started_at?: string;
  start_id?: string;
  pending?: string[];
  reconciled?: boolean;
  differences?: Record<string, unknown>;
  observation_complete?: boolean;
  sample_complete?: boolean;
  event?: {
    kind?: string;
    date?: string;
    price?: number;
    quantity?: number;
    order_id?: string;
    signal_id?: string;
  };
  event_id?: string;
  signal?: {
    id?: string;
    observation_month?: string;
    period?: string;
    target?: number;
    used?: boolean;
  };
  signal_window?: Record<string, unknown>;
}

const EVENT_LABELS: Record<string, string> = {
  signal: '信号',
  order: '委托',
  fill: '成交',
  settle: '结算',
  cancel: '撤单',
  pause: '暂停',
  mark: '估值',
  dividend: '分红',
  fee: '费用',
  fx: '汇兑',
};

function fmtNum(value: unknown, digits = 0): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  return value.toLocaleString('en-US', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

function accountText(raw: RawSimResult['account']): string {
  if (typeof raw === 'string' && raw.trim()) return raw;
  if (raw && typeof raw === 'object' && typeof raw.id === 'string' && raw.id.trim()) return raw.id;
  return '--';
}

function hasCredentialInterruption(records: Entry[]): boolean {
  return records.some((row) => {
    const res = row.result as unknown as RawSimResult;
    if (res.status === 'blocked' && !res.signal_window) return true;
    return (res.gaps ?? []).some(
      (g) => g.blocked.includes('凭据') || g.blocked.includes('账户核验') || g.blocked.includes('缺少服务端核验'),
    );
  });
}

export function buildFreezeChecklist(snapshot: Snapshot): FreezeConditionItem[] {
  const active = usableEntries(snapshot);
  const runs = simulationRuns(snapshot);
  const latestRun = runs[0]?.latest;
  const latestFreeze = active.find((r) => r.action === 'freeze');
  const latestApprove = active.find((r) => r.action === 'approve');

  const source = (latestRun?.result ?? latestFreeze?.result) as unknown as RawSimResult | undefined;
  const approveRes = latestApprove?.result as unknown as RawSimResult | undefined;

  const duration = typeof source?.duration === 'number' && source.duration >= 1 ? source.duration : null;
  const elapsed = typeof source?.elapsed_days === 'number' ? source.elapsed_days : null;
  const durationRatio =
    duration !== null && elapsed !== null ? Math.max(0, Math.min(1, elapsed / duration)) : undefined;

  const requiredEvents = Array.isArray(source?.required_events) ? source.required_events : [];
  const missingEvents = Array.isArray(source?.missing_events) ? source.missing_events : [];
  const eventsOk = requiredEvents.length > 0 && missingEvents.length === 0;

  const maxOrderValue = source?.limits?.max_order_value;
  const limitsOk = typeof maxOrderValue === 'number' && Number.isFinite(maxOrderValue) && maxOrderValue > 0;

  const boundVersion = typeof source?.version === 'string' && source.version.trim() ? source.version : '';
  const approveValid =
    approveRes?.decision === 'approve' &&
    approveRes?.state === 'approved' &&
    Boolean(approveRes.expires_at) &&
    Date.parse(String(approveRes.expires_at)) > Date.now();
  const versionOk = Boolean(boundVersion) && (Boolean(latestRun) || approveValid);

  return [
    {
      key: 'duration',
      label: '观察时长',
      satisfied: duration !== null && (elapsed === null || elapsed >= duration),
      summary:
        duration !== null
          ? elapsed !== null
            ? `${fmtNum(elapsed)} / ${fmtNum(duration)} 天`
            : `已冻结 ${fmtNum(duration)} 天`
          : '未冻结',
      detail:
        duration !== null
          ? typeof source?.missing_days === 'number' && source.missing_days > 0
            ? `尚缺 ${fmtNum(source.missing_days)} 个对账日`
            : '须按自然日持续逐日对账至期满'
          : '请先在冻结模拟条件中设定 1–3650 天观察期',
      progressRatio: durationRatio,
    },
    {
      key: 'required_events',
      label: '必经事件',
      satisfied: eventsOk,
      summary:
        requiredEvents.length > 0
          ? missingEvents.length === 0
            ? `已齐备 (${requiredEvents.length} 项)`
            : `尚缺 ${missingEvents.length} / ${requiredEvents.length} 项`
          : '未冻结',
      detail:
        requiredEvents.length > 0
          ? missingEvents.length > 0
            ? `待补：${missingEvents.map((k) => EVENT_LABELS[k] || k).join('、')}`
            : `必经：${requiredEvents.map((k) => EVENT_LABELS[k] || k).join('、')}`
          : '须至少勾选一项模拟必经事件',
    },
    {
      key: 'risk_limits',
      label: '风险限额',
      satisfied: limitsOk,
      summary: limitsOk ? `单笔上限 ${fmtNum(maxOrderValue, 2)}` : '未设置',
      detail: limitsOk ? '委托金额与成交额均受冻结限额约束' : '须明确单笔委托上限 (max_order_value)',
    },
    {
      key: 'approved_version',
      label: '批准版本',
      satisfied: versionOk,
      summary: boundVersion ? boundVersion : '未绑定',
      detail: latestRun
        ? `已由独立模拟审批启动 · 账户 ${accountText(source?.account)}`
        : approveValid
          ? `模拟审批有效至 ${approveRes?.expires_at}`
          : '须在研究批准之外完成独立的模拟审批',
    },
  ];
}

export function extractSimulationTimelines(snapshot: Snapshot): SimulationRunTimeline[] {
  const runs = simulationRuns(snapshot);
  const isSample = snapshot.mode === 'sample';

  return runs.map(({ id, latest }) => {
    const history = snapshot.records.filter(
      (row) =>
        row.current !== false &&
        ((row.action === 'start' && row.id === id) ||
          (['event', 'reconcile', 'resume'].includes(row.action) && row.result.start_id === id)),
    );
    const latestRes = latest.result as unknown as RawSimResult;
    const missingPeriods = Array.isArray(latestRes.missing_periods) ? latestRes.missing_periods : [];
    const missingDays = typeof latestRes.missing_days === 'number' ? latestRes.missing_days : null;
    const missingEvents = Array.isArray(latestRes.missing_events) ? latestRes.missing_events : [];
    const pendingOrders = Array.isArray(latestRes.pending) ? latestRes.pending : [];
    const diffs = latestRes.differences ?? {};
    const reconcileMismatch =
      Object.keys(diffs).length > 0 ||
      (latest.action === 'reconcile' && latestRes.reconciled === false);
    const credentialInterrupted = hasCredentialInterruption(history);

    // Group events by UTC observation month + strategy month
    const monthBuckets = new Map<
      string,
      {
        observationMonth: string;
        strategyMonth: string;
        stages: Record<'signal' | 'order' | 'fill' | 'settle', StageStepStatus>;
        reconciled: boolean | null;
        extraNotes: string[];
      }
    >();

    const makeDefaultStages = (): Record<'signal' | 'order' | 'fill' | 'settle', StageStepStatus> => ({
      signal: { kind: 'signal', label: '信号 (signal)', state: 'pending', timestamp: '--', detail: '待登记' },
      order: { kind: 'order', label: '委托 (order)', state: 'pending', timestamp: '--', detail: '待登记' },
      fill: { kind: 'fill', label: '成交 (fill)', state: 'pending', timestamp: '--', detail: '待回执' },
      settle: { kind: 'settle', label: '结算 (settle)', state: 'pending', timestamp: '--', detail: '待结算' },
    });

    let currentStrategyMonth = latestRes.signal?.period || '--';
    for (const row of history) {
      const res = row.result as unknown as RawSimResult;
      const obsMonth = res.signal?.observation_month || row.created_at.slice(0, 7) || '--';
      if (res.signal?.period) currentStrategyMonth = res.signal.period;
      const stratMonth = res.signal?.period || currentStrategyMonth;
      const bucketKey = `${obsMonth}|${stratMonth}`;
      let bucket = monthBuckets.get(bucketKey);
      if (!bucket) {
        bucket = {
          observationMonth: obsMonth,
          strategyMonth: stratMonth,
          stages: makeDefaultStages(),
          reconciled: null,
          extraNotes: [],
        };
        monthBuckets.set(bucketKey, bucket);
      }

      const ev = res.event;
      const kind = ev?.kind;
      const stamp = row.created_at.slice(0, 16).replace('T', ' ');
      if (row.action === 'event' && res.status === 'blocked') {
        const blockReason = res.gaps?.[0]?.blocked || '事件被阻塞';
        if (res.signal_window) {
          bucket.stages.signal = {
            kind: 'signal',
            label: '信号 (signal)',
            state: 'blocked',
            timestamp: stamp,
            detail: blockReason,
          };
        } else {
          bucket.extraNotes.push(`${stamp} · 凭据或核验中断：${blockReason}`);
        }
      } else if (kind === 'signal') {
        bucket.stages.signal = {
          kind: 'signal',
          label: '信号 (signal)',
          state: 'done',
          timestamp: stamp,
          detail:
            typeof res.signal?.target === 'number'
              ? `目标仓位 ${(res.signal.target * 100).toFixed(0)}%`
              : '已登记当月信号',
        };
      } else if (kind === 'order') {
        bucket.stages.order = {
          kind: 'order',
          label: '委托 (order)',
          state: 'done',
          timestamp: stamp,
          detail: `委托 ${ev?.order_id || '--'} · 数量 ${fmtNum(ev?.quantity)}`,
        };
      } else if (kind === 'fill') {
        bucket.stages.fill = {
          kind: 'fill',
          label: '成交 (fill)',
          state: 'done',
          timestamp: stamp,
          detail: `成交价 ${fmtNum(ev?.price, 4)} · 数量 ${fmtNum(ev?.quantity)}`,
        };
      } else if (kind === 'settle') {
        bucket.stages.settle = {
          kind: 'settle',
          label: '结算 (settle)',
          state: 'done',
          timestamp: stamp,
          detail: `委托 ${ev?.order_id || '--'} 已结算`,
        };
      } else if (kind === 'cancel' || kind === 'pause' || kind === 'end') {
        bucket.extraNotes.push(`${stamp} · ${EVENT_LABELS[kind] || kind}`);
      } else if (row.action === 'reconcile') {
        bucket.reconciled = Boolean(res.reconciled);
        if (!res.reconciled) {
          bucket.extraNotes.push(`${stamp} · 对账存在差异或未结在途`);
        }
      } else if (row.action === 'resume') {
        bucket.extraNotes.push(`${stamp} · 对账后恢复模拟`);
      }
    }

    const months: MonthlyTimelineCard[] = Array.from(monthBuckets.entries())
      .map(([key, bucket]) => ({
        key,
        observationMonth: bucket.observationMonth,
        strategyMonth: bucket.strategyMonth,
        stages: [bucket.stages.signal, bucket.stages.order, bucket.stages.fill, bucket.stages.settle],
        reconciled: bucket.reconciled,
        extraNotes: bucket.extraNotes,
      }))
      .reverse();

    // Sample runs NEVER count as real observation_complete.
    const realObservationComplete = !isSample && Boolean(latestRes.observation_complete);

    return {
      runId: id,
      account: accountText(latestRes.account),
      state: latestRes.state || 'unknown',
      isSample,
      observationComplete: realObservationComplete,
      sampleComplete: isSample && Boolean(latestRes.sample_complete),
      startedAt: latestRes.started_at || '--',
      expiresAt: latestRes.expires_at || '--',
      durationDays: typeof latestRes.duration === 'number' ? latestRes.duration : null,
      elapsedDays: typeof latestRes.elapsed_days === 'number' ? latestRes.elapsed_days : null,
      missingPeriods,
      missingReconciliationDays: missingDays,
      missingEvents,
      reconciled: Boolean(latestRes.reconciled),
      pendingOrders,
      credentialInterrupted,
      reconcileMismatch,
      months,
      gaps: Array.isArray(latestRes.gaps) ? latestRes.gaps : [],
    };
  });
}

function stageIconName(state: StageStepStatus['state']): string {
  if (state === 'done') return 'checkCircle';
  if (state === 'blocked') return 'errorCircle';
  if (state === 'warning') return 'warning';
  return 'clock';
}

function stageIconClass(state: StageStepStatus['state']): string {
  if (state === 'done') return 'ui-icon rsi-m6-icon-ok';
  if (state === 'blocked') return 'ui-icon rsi-m6-icon-danger';
  if (state === 'warning') return 'ui-icon rsi-m6-icon-warn';
  return 'ui-icon rsi-m6-icon-muted';
}

export function RsiSimulationCockpit({
  snapshot,
  controlsUrl = stageUrl('controls'),
  onRefresh,
}: RsiSimulationCockpitProps) {
  const entries = useMemo(() => usableEntries(snapshot), [snapshot]);
  const checklist = useMemo(() => buildFreezeChecklist(snapshot), [snapshot]);
  const timelines = useMemo(() => extractSimulationTimelines(snapshot), [snapshot]);

  const latestDecide = entries.find((r) => r.action === 'decide');
  const decideRes = latestDecide?.result as unknown as RawSimResult | undefined;
  const studyApproved = decideRes?.status === 'complete' && decideRes?.decision === 'approve';

  const latestApprove = entries.find((r) => r.action === 'approve');
  const simApproveRes = latestApprove?.result as unknown as RawSimResult | undefined;
  const simApproved =
    simApproveRes?.decision === 'approve' &&
    simApproveRes?.state === 'approved' &&
    Boolean(simApproveRes.expires_at) &&
    Date.parse(String(simApproveRes.expires_at)) > Date.now();

  const stopPaused = Boolean(
    snapshot.controls?.research_paused || snapshot.controls?.simulation_paused,
  );
  const interruptedRun = timelines.find((run) => run.credentialInterrupted);
  const mismatchRun = timelines.find((run) => run.reconcileMismatch);

  return (
    <section
      className="rsi-m5m7-section"
      aria-label="M6 模拟观察驾驶舱"
      data-rsi-m6-cockpit=""
    >
      <div className="rsi-m5m7-header">
        <div className="rsi-m5m7-title-group">
          <ShellIcon name="activity" className="ui-icon" />
          <h2 className="rsi-m5m7-title">模拟观察驾驶舱（独立审批与 UTC 逐月台账）</h2>
          {snapshot.mode === 'sample' ? (
            <Badge tone="neutral" size="sm" data-rsi-m6-sample-badge="">
              隔离样例模式 · 不计入真实观察
            </Badge>
          ) : (
            <Badge tone="info" size="sm">
              真实模拟观察
            </Badge>
          )}
        </div>
        {onRefresh ? (
          <div className="rsi-m5m7-actions">
            <Button size="sm" variant="secondary" onClick={onRefresh}>
              刷新状态
            </Button>
          </div>
        ) : null}
      </div>

      {/* Top StatusBanners: global/project stop, credential interruption, or reconciliation mismatch */}
      {stopPaused ? (
        <StatusBanner
          tone="danger"
          title="全局或项目已触发停止控制"
          data-rsi-m6-stop-banner=""
          actions={<a href={controlsUrl}>查看停止与恢复</a>}
        >
          {snapshot.controls?.reason || '研究或模拟已暂停。恢复研究后仍须逐次核清对账并单独恢复模拟。'}
        </StatusBanner>
      ) : null}

      {interruptedRun ? (
        <StatusBanner
          tone="danger"
          title={`运行 ${interruptedRun.runId} 因账户凭据中断已暂停`}
          data-rsi-m6-credential-banner=""
        >
          服务端账户核验凭据缺失导致连续观察中断；后续对账仅用于善后核清，本次运行不能通过真实观察或晋升。
        </StatusBanner>
      ) : null}

      {mismatchRun ? (
        <StatusBanner
          tone="warning"
          title={`运行 ${mismatchRun.runId} 存在对账差异或未结在途`}
          data-rsi-m6-reconcile-banner=""
        >
          账户台账与外部对账单不一致，模拟已自动暂停且禁止恢复或晋升，请核清差异后重新对账。
        </StatusBanner>
      ) : null}

      {/* Study approval vs Simulation approval separation */}
      <div className="rsi-m6-approval-bar" data-rsi-m6-approval-separation="">
        <div className="rsi-m6-approval-item">
          <div className="rsi-m6-approval-top">
            <span className="rsi-m5m7-subtitle">研究验收批准（仅限历史回测）</span>
            <Badge tone={studyApproved ? 'success' : 'warning'} size="sm">
              {studyApproved ? '已批准研究' : '未完成研究批准'}
            </Badge>
          </div>
          <span className="rsi-m5m7-subtitle">
            {studyApproved
              ? `记录 ${latestDecide?.id} · 不可直接代替模拟审批`
              : '请先在研究复核阶段完成用户批准'}
          </span>
        </div>

        <div className="rsi-m6-approval-item">
          <div className="rsi-m6-approval-top">
            <span className="rsi-m5m7-subtitle">模拟运行批准（独立授权）</span>
            <Badge tone={simApproved ? 'success' : 'warning'} size="sm">
              {simApproved ? '已独立批准模拟' : '待独立审批'}
            </Badge>
          </div>
          <span className="rsi-m5m7-subtitle">
            {simApproved
              ? `有效期至 ${simApproveRes?.expires_at}`
              : '须先冻结 4 项观察条件，再单独签署模拟审批有效期'}
          </span>
        </div>
      </div>

      {/* 4-Condition Freeze Checklist */}
      <div className="rsi-m5m7-subblock">
        <div className="rsi-m5m7-subhead">
          <h3>四项冻结条件核查</h3>
          <span className="rsi-m5m7-subtitle">
            已满足 {checklist.filter((item) => item.satisfied).length} / {checklist.length}
          </span>
        </div>
        <div className="rsi-m6-checklist" data-rsi-m6-checklist="">
          {checklist.map((item) => (
            <div key={item.key} className="rsi-m6-check-item" data-rsi-freeze-check={item.key}>
              <div className="rsi-m6-check-head">
                <span className="rsi-m6-check-label">
                  <ShellIcon
                    name={item.satisfied ? 'checkCircle' : 'warning'}
                    className={item.satisfied ? 'ui-icon rsi-m6-icon-ok' : 'ui-icon rsi-m6-icon-warn'}
                  />
                  <span>{item.label}</span>
                </span>
                <span
                  className="rsi-num-inline rsi-ellipsis"
                  data-tooltip={item.summary}
                >
                  {item.summary}
                </span>
              </div>
              {typeof item.progressRatio === 'number' ? (
                <div className="rsi-m6-progress-track" aria-hidden="true">
                  <div
                    className="rsi-m6-progress-fill"
                    style={{ transform: `scaleX(${item.progressRatio})` }}
                  />
                </div>
              ) : null}
              <span className="rsi-m5m7-subtitle rsi-ellipsis" data-tooltip={item.detail}>
                {item.detail}
              </span>
            </div>
          ))}
        </div>
      </div>

      {/* UTC Monthly Timeline Cards */}
      {timelines.length === 0 ? (
        <StateView variant="empty" title="尚未启动模拟观察运行">
          完成账户回测、四项条件冻结与独立模拟审批后，启动模拟即可在此追踪 UTC 逐月信号→委托→成交→结算流水。
        </StateView>
      ) : (
        timelines.map((run) => (
          <div key={run.runId} className="rsi-m6-run-block" data-rsi-m6-run={run.runId}>
            <div className="rsi-m5m7-header">
              <div className="rsi-m5m7-title-group">
                <ShellIcon name="calendarClock" className="ui-icon" />
                <strong className="rsi-ellipsis" data-tooltip={`运行编号 ${run.runId}`}>
                  账户 {run.account} · {run.runId}
                </strong>
                <Badge
                  tone={run.observationComplete ? 'success' : run.isSample ? 'neutral' : 'warning'}
                  size="sm"
                  data-rsi-m6-obs-badge=""
                >
                  {run.isSample
                    ? '样例流程（不计入真实观察）'
                    : run.observationComplete
                      ? '真实观察已完成'
                      : '观察未完成'}
                </Badge>
              </div>
              <Badge tone={run.reconciled ? 'success' : 'warning'} size="sm">
                {run.reconciled ? '已对账' : '待对账'}
              </Badge>
            </div>

            <div className="rsi-m6-run-kpis">
              <span className="rsi-m6-run-kpi">
                运行状态 <strong>{run.state}</strong>
              </span>
              <span className="rsi-m6-run-kpi">
                已过 / 冻结天数{' '}
                <strong className="rsi-num-inline">
                  {fmtNum(run.elapsedDays)} / {fmtNum(run.durationDays)}
                </strong>
              </span>
              <span className="rsi-m6-run-kpi">
                缺少对账天数{' '}
                <strong
                  className={`rsi-num-inline ${
                    run.missingReconciliationDays && run.missingReconciliationDays > 0
                      ? 'rsi-num-danger'
                      : ''
                  }`}
                  data-rsi-m6-missing-days=""
                >
                  {fmtNum(run.missingReconciliationDays)}
                </strong>
              </span>
              <span className="rsi-m6-run-kpi">
                遗漏策略月{' '}
                <strong data-rsi-m6-missing-periods="">
                  {run.missingPeriods.length > 0 ? run.missingPeriods.join('、') : '无'}
                </strong>
              </span>
              <span className="rsi-m6-run-kpi">
                在途委托 <strong className="rsi-num-inline">{fmtNum(run.pendingOrders.length)}</strong>
              </span>
              <span className="rsi-m6-run-kpi">
                批准有效期 <strong className="rsi-num-inline">{run.expiresAt}</strong>
              </span>
            </div>

            <div className="rsi-m6-timeline-list">
              {run.months.map((month) => (
                <div key={month.key} className="rsi-m6-month-card" data-rsi-m6-month={month.observationMonth}>
                  <div className="rsi-m6-month-head">
                    <span className="rsi-m5m7-title-group">
                      <strong>UTC 观察月 {month.observationMonth}</strong>
                      <span className="rsi-m5m7-subtitle">策略月 {month.strategyMonth}</span>
                    </span>
                    {month.reconciled !== null ? (
                      <Badge tone={month.reconciled ? 'success' : 'warning'} size="sm">
                        {month.reconciled ? '当月已对账' : '当月对账未清'}
                      </Badge>
                    ) : null}
                  </div>

                  <div className="rsi-m6-stage-track">
                    {month.stages.map((step) => (
                      <div
                        key={step.kind}
                        className="rsi-m6-stage-node"
                        data-stage-state={step.state}
                      >
                        <div className="rsi-m6-stage-top">
                          <span>{step.label}</span>
                          <ShellIcon name={stageIconName(step.state)} className={stageIconClass(step.state)} />
                        </div>
                        <span className="rsi-m6-stage-detail rsi-num-inline">{step.timestamp}</span>
                        <span className="rsi-m6-stage-detail rsi-ellipsis" data-tooltip={step.detail}>
                          {step.detail}
                        </span>
                      </div>
                    ))}
                  </div>

                  {month.extraNotes.length > 0 ? (
                    <span
                      className="rsi-m5m7-subtitle rsi-ellipsis"
                      data-tooltip={month.extraNotes.join('；')}
                    >
                      附加记录：{month.extraNotes.join('；')}
                    </span>
                  ) : null}
                </div>
              ))}
            </div>
          </div>
        ))
      )}
    </section>
  );
}
