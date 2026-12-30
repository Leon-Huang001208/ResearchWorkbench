import { useMemo } from 'react';
import { Badge, Button, StateView, StatusBanner } from '../components';
import { ShellIcon } from '../icons';
import { simulationRuns, usableEntries, type Entry, type Gap, type Snapshot } from '../rsi-model';
import { stageUrl } from '../rsi-navigation';
import '../styles/rsi-workbench-m5m7.css';
import '../styles/rsi-m6m7-editorial.css';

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
  stateLabel: string;
  isSample: boolean;
  observationComplete: boolean;
  sampleComplete: boolean;
  startedAt: string;
  expiresAt: string;
  durationDays: number | null;
  elapsedDays: number | null;
  remainingDays: number | null;
  progressRatio: number | null;
  latestTargetWeight: number | null;
  latestSignalPeriod: string;
  requiredEvents: string[];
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
  end: '结束',
  mark: '估值',
  dividend: '分红',
  fee: '费用',
  fx: '汇兑',
};

const SIM_STATE_LABELS: Record<string, string> = {
  running: '运行中',
  paused: '已暂停',
  ended: '已结束',
  stopped: '已停止',
  approved: '已批准',
  unknown: '状态未知',
};

export function formatSimState(state: string): string {
  return SIM_STATE_LABELS[state] ?? '状态未知';
}

function fmtNum(value: unknown, digits = 0): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  return value.toLocaleString('en-US', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

function fmtPct(value: number | null, digits = 1): string {
  if (value === null || !Number.isFinite(value)) return '--';
  return `${(value * 100).toLocaleString('en-US', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })}%`;
}

function fmtShortDate(iso: string): string {
  if (!iso || iso === '--') return '--';
  return iso.length >= 10 ? iso.slice(0, 10) : iso;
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
            : '按自然日逐日对账至观察期满'
          : '先在冻结模拟条件中设定 1–3650 天观察期',
      progressRatio: durationRatio,
    },
    {
      key: 'required_events',
      label: '必经事件',
      satisfied: eventsOk,
      summary:
        requiredEvents.length > 0
          ? missingEvents.length === 0
            ? `已齐备 ${requiredEvents.length} 项`
            : `待补 ${missingEvents.length} / ${requiredEvents.length} 项`
          : '未冻结',
      detail:
        requiredEvents.length > 0
          ? missingEvents.length > 0
            ? `待补：${missingEvents.map((k) => EVENT_LABELS[k] || k).join('、')}`
            : `必经：${requiredEvents.map((k) => EVENT_LABELS[k] || k).join('、')}`
          : '至少勾选一项模拟必经事件',
    },
    {
      key: 'risk_limits',
      label: '风险限额',
      satisfied: limitsOk,
      summary: limitsOk ? `单笔上限 ${fmtNum(maxOrderValue, 2)}` : '未设置',
      detail: limitsOk ? '委托金额与成交额均受冻结限额约束' : '须明确单笔委托金额上限',
    },
    {
      key: 'approved_version',
      label: '批准版本',
      satisfied: versionOk,
      summary: boundVersion ? boundVersion : '未绑定',
      detail: latestRun
        ? `独立模拟审批已启动 · 账户 ${accountText(source?.account)}`
        : approveValid
          ? `模拟审批有效至 ${fmtShortDate(String(approveRes?.expires_at ?? ''))}`
          : '须在研究批准之外完成独立模拟审批',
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
    const durationDays = typeof latestRes.duration === 'number' && Number.isFinite(latestRes.duration)
      ? latestRes.duration
      : null;
    const elapsedDays = typeof latestRes.elapsed_days === 'number' && Number.isFinite(latestRes.elapsed_days)
      ? latestRes.elapsed_days
      : null;
    const remainingDays =
      durationDays !== null && elapsedDays !== null ? Math.max(0, durationDays - elapsedDays) : null;
    const progressRatio =
      durationDays !== null && durationDays > 0 && elapsedDays !== null
        ? Math.max(0, Math.min(1, elapsedDays / durationDays))
        : null;

    const requiredEvents = Array.isArray(latestRes.required_events) ? latestRes.required_events : [];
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
      signal: { kind: 'signal', label: '信号', state: 'pending', timestamp: '--', detail: '待登记' },
      order: { kind: 'order', label: '委托', state: 'pending', timestamp: '--', detail: '待登记' },
      fill: { kind: 'fill', label: '成交', state: 'pending', timestamp: '--', detail: '待回执' },
      settle: { kind: 'settle', label: '结算', state: 'pending', timestamp: '--', detail: '待结算' },
    });

    let currentStrategyMonth = latestRes.signal?.period || '--';
    let latestTargetWeight: number | null =
      typeof latestRes.signal?.target === 'number' && Number.isFinite(latestRes.signal.target)
        ? latestRes.signal.target
        : null;
    let latestSignalPeriod = latestRes.signal?.period || '--';

    for (const row of history) {
      const res = row.result as unknown as RawSimResult;
      const obsMonth = res.signal?.observation_month || row.created_at.slice(0, 7) || '--';
      if (res.signal?.period) currentStrategyMonth = res.signal.period;
      if (typeof res.signal?.target === 'number' && Number.isFinite(res.signal.target)) {
        latestTargetWeight = res.signal.target;
        latestSignalPeriod = res.signal.period || obsMonth;
      }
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
            label: '信号',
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
          label: '信号',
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
          label: '委托',
          state: 'done',
          timestamp: stamp,
          detail: `委托 ${ev?.order_id || '--'} · 数量 ${fmtNum(ev?.quantity)}`,
        };
      } else if (kind === 'fill') {
        bucket.stages.fill = {
          kind: 'fill',
          label: '成交',
          state: 'done',
          timestamp: stamp,
          detail: `成交价 ${fmtNum(ev?.price, 4)} · 数量 ${fmtNum(ev?.quantity)}`,
        };
      } else if (kind === 'settle') {
        bucket.stages.settle = {
          kind: 'settle',
          label: '结算',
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
    const rawState = latestRes.state || 'unknown';

    return {
      runId: id,
      account: accountText(latestRes.account),
      state: rawState,
      stateLabel: formatSimState(rawState),
      isSample,
      observationComplete: realObservationComplete,
      sampleComplete: isSample && Boolean(latestRes.sample_complete),
      startedAt: latestRes.started_at || '--',
      expiresAt: latestRes.expires_at || '--',
      durationDays,
      elapsedDays,
      remainingDays,
      progressRatio,
      latestTargetWeight,
      latestSignalPeriod,
      requiredEvents,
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
  const hasPausedRun = stopPaused || timelines.some((run) => run.state === 'paused' || run.state === 'stopped');

  return (
    <section
      className="rsi-m5m7-section rsi-m6-editorial"
      aria-label="M6 模拟观察驾驶舱"
      data-rsi-m6-cockpit=""
    >
      {/* Editorial Header */}
      <div className="rsi-editorial-head">
        <div className="rsi-editorial-title-row">
          <ShellIcon name="activity" className="ui-icon" />
          <h2 className="rsi-editorial-title">模拟运行与逐日对账</h2>
          {snapshot.mode === 'sample' ? (
            <Badge tone="neutral" size="sm" data-rsi-m6-sample-badge="">
              隔离样例 · 不计入真实观察
            </Badge>
          ) : (
            <Badge tone="info" size="sm">
              真实模拟观察
            </Badge>
          )}
        </div>
        {onRefresh ? (
          <div className="rsi-m5m7-actions">
            <Button size="sm" variant="ghost" onClick={onRefresh}>
              <ShellIcon name="refresh" className="ui-icon" />
              刷新
            </Button>
          </div>
        ) : null}
      </div>

      {/* Compact 1-line Approval & Control Summary Strip */}
      <div className="rsi-m6-status-strip" data-rsi-m6-approval-separation="">
        <div className="rsi-m6-approval-pair">
          <span className="rsi-m6-approval-entry">
            <ShellIcon
              name={studyApproved ? 'checkCircle' : 'clock'}
              className={studyApproved ? 'ui-icon rsi-m6-icon-ok' : 'ui-icon rsi-m6-icon-muted'}
            />
            <span className="rsi-m6-approval-name">研究验收批准</span>
            <Badge tone={studyApproved ? 'success' : 'warning'} size="sm">
              {studyApproved ? '已批准' : '未完成'}
            </Badge>
            <span
              className="rsi-ellipsis"
              data-tooltip={
                studyApproved
                  ? `记录 ${latestDecide?.id} · 仅限历史回测，不可替代模拟审批`
                  : '须先在研究复核阶段完成批准'
              }
            >
              {studyApproved ? `${latestDecide?.id} · 不替代模拟审批` : '待研究复核'}
            </span>
          </span>

          <span className="rsi-m6-approval-entry">
            <ShellIcon
              name={simApproved ? 'checkCircle' : 'clock'}
              className={simApproved ? 'ui-icon rsi-m6-icon-ok' : 'ui-icon rsi-m6-icon-muted'}
            />
            <span className="rsi-m6-approval-name">独立模拟审批</span>
            <Badge tone={simApproved ? 'success' : 'warning'} size="sm">
              {simApproved ? '已独立授权' : '待审批'}
            </Badge>
            <span
              className="rsi-num-inline rsi-ellipsis"
              data-tooltip={
                simApproved
                  ? `独立模拟审批有效期至 ${simApproveRes?.expires_at}`
                  : '冻结 4 项观察条件后单独签署模拟审批'
              }
            >
              {simApproved ? `有效至 ${fmtShortDate(String(simApproveRes?.expires_at ?? ''))}` : '须先冻结条件'}
            </span>
          </span>
        </div>

        {hasPausedRun ? (
          <a className="rsi-editorial-link" href={controlsUrl} data-rsi-m6-controls-link="">
            <span>前往停止与恢复</span>
            <ShellIcon name="arrowRight" className="ui-icon" />
          </a>
        ) : null}
      </div>

      {/* Top StatusBanners: global/project stop, credential interruption, or reconciliation mismatch */}
      {stopPaused ? (
        <StatusBanner
          tone="danger"
          title="全局或项目已触发停止控制"
          data-rsi-m6-stop-banner=""
          actions={
            <a className="rsi-editorial-link" href={controlsUrl}>
              <span>查看停止与恢复</span>
              <ShellIcon name="arrowRight" className="ui-icon" />
            </a>
          }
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

      {/* Borderless 4-Condition Freeze Checklist */}
      <div className="rsi-m6-freeze-block">
        <div className="rsi-editorial-subhead">
          <h3>四项冻结条件</h3>
          <span className="rsi-editorial-meta rsi-num-inline">
            已满足 {checklist.filter((item) => item.satisfied).length} / {checklist.length}
          </span>
        </div>
        <div className="rsi-m6-freeze-grid" data-rsi-m6-checklist="">
          {checklist.map((item) => (
            <div key={item.key} className="rsi-m6-freeze-item" data-rsi-freeze-check={item.key}>
              <div className="rsi-m6-freeze-head">
                <ShellIcon
                  name={item.satisfied ? 'checkCircle' : 'warning'}
                  className={item.satisfied ? 'ui-icon rsi-m6-icon-ok' : 'ui-icon rsi-m6-icon-warn'}
                />
                <span>{item.label}</span>
              </div>
              <span className="rsi-m6-freeze-value rsi-ellipsis" data-tooltip={item.summary}>
                {item.summary}
              </span>
              <span className="rsi-editorial-meta rsi-ellipsis" data-tooltip={item.detail}>
                {item.detail}
              </span>
            </div>
          ))}
        </div>
      </div>

      {/* Simulation Runs */}
      {timelines.length === 0 ? (
        <StateView variant="empty" title="尚未启动模拟观察运行">
          完成账户回测、四项条件冻结与独立模拟审批后，启动模拟即可在此追踪观察月（UTC）信号、委托、成交与结算台账。
        </StateView>
      ) : (
        timelines.map((run) => {
          const hasGaps =
            run.missingPeriods.length > 0 ||
            (run.missingReconciliationDays !== null && run.missingReconciliationDays > 0) ||
            run.missingEvents.length > 0;
          const missingSet = new Set(run.missingEvents);

          return (
            <div key={run.runId} className="rsi-m6-run-editorial" data-rsi-m6-run={run.runId}>
              {/* Run Identity Row */}
              <div className="rsi-m6-run-head">
                <div className="rsi-m6-run-identity">
                  <ShellIcon name="calendarClock" className="ui-icon" />
                  <span className="rsi-m6-run-account rsi-ellipsis" data-tooltip={`账户 ${run.account}`}>
                    账户 {run.account}
                  </span>
                  <span className="rsi-editorial-mono rsi-ellipsis" data-tooltip={`运行编号 ${run.runId}`}>
                    {run.runId}
                  </span>
                  <Badge
                    tone={
                      run.state === 'running'
                        ? 'success'
                        : run.state === 'paused' || run.state === 'stopped'
                          ? 'warning'
                          : 'neutral'
                    }
                    size="sm"
                  >
                    {run.stateLabel}
                  </Badge>
                </div>

                <div className="rsi-m6-run-badges">
                  <Badge
                    tone={run.observationComplete ? 'success' : run.isSample ? 'neutral' : 'warning'}
                    size="sm"
                    data-rsi-m6-obs-badge=""
                  >
                    {run.isSample
                      ? '样例流程（不计入真实观察）'
                      : run.observationComplete
                        ? '真实观察已完成'
                        : '观察进行中'}
                  </Badge>
                  <Badge tone={run.reconciled ? 'success' : 'warning'} size="sm">
                    {run.reconciled ? '已对账' : '待对账'}
                  </Badge>
                </div>
              </div>

              {/* Clean Thin 3px Observation Progress Track */}
              {run.progressRatio !== null ? (
                <div className="rsi-m6-obs-bar-wrap" data-rsi-m6-progress="">
                  <div className="rsi-m6-obs-track" aria-hidden="true">
                    <div
                      className="rsi-m6-obs-progress-fill"
                      style={{ transform: `scaleX(${run.progressRatio})` }}
                    />
                  </div>
                  <div className="rsi-m6-obs-caption">
                    <span className="rsi-num-inline">
                      观察进度 {Math.round(run.progressRatio * 100)}% · 起算 {fmtShortDate(run.startedAt)}
                    </span>
                    <span className="rsi-num-inline">
                      审批有效期至 {fmtShortDate(run.expiresAt)}
                    </span>
                  </div>
                </div>
              ) : null}

              {/* 4-Column Elevated Editorial KPI Strip (--text-3xl) */}
              <div className="rsi-editorial-kpi-grid" data-rsi-m6-kpi-strip="">
                <div className="rsi-editorial-kpi">
                  <span className="rsi-editorial-kpi-label">观察进度天数</span>
                  <div className="rsi-editorial-kpi-value">
                    <span>{fmtNum(run.elapsedDays)}</span>
                    {run.durationDays !== null ? (
                      <span className="rsi-editorial-kpi-unit">/ {fmtNum(run.durationDays)} 天</span>
                    ) : null}
                  </div>
                  <span className="rsi-editorial-kpi-sub rsi-num-inline">
                    起算 {fmtShortDate(run.startedAt)}
                  </span>
                </div>

                <div className="rsi-editorial-kpi">
                  <span className="rsi-editorial-kpi-label">剩余天数</span>
                  <div className="rsi-editorial-kpi-value">
                    <span>{fmtNum(run.remainingDays)}</span>
                    {run.remainingDays !== null ? (
                      <span className="rsi-editorial-kpi-unit">天</span>
                    ) : null}
                  </div>
                  <span className="rsi-editorial-kpi-sub rsi-num-inline">
                    {run.remainingDays === 0 ? '已达观察时长' : `审批有效至 ${fmtShortDate(run.expiresAt)}`}
                  </span>
                </div>

                <div className="rsi-editorial-kpi">
                  <span className="rsi-editorial-kpi-label">缺失对账天数</span>
                  <div className="rsi-editorial-kpi-value">
                    <span
                      className={
                        run.missingReconciliationDays && run.missingReconciliationDays > 0
                          ? 'rsi-num-danger'
                          : ''
                      }
                      data-rsi-m6-missing-days=""
                    >
                      {fmtNum(run.missingReconciliationDays)}
                    </span>
                    {run.missingReconciliationDays !== null ? (
                      <span className="rsi-editorial-kpi-unit">天</span>
                    ) : null}
                  </div>
                  <span className="rsi-editorial-kpi-sub rsi-num-inline">
                    在途委托 {fmtNum(run.pendingOrders.length)} 笔
                  </span>
                </div>

                <div className="rsi-editorial-kpi">
                  <span className="rsi-editorial-kpi-label">最新目标仓位</span>
                  <div className="rsi-editorial-kpi-value" data-rsi-m6-latest-target="">
                    <span>{fmtPct(run.latestTargetWeight, 1)}</span>
                  </div>
                  <span className="rsi-editorial-kpi-sub rsi-num-inline">
                    {run.latestTargetWeight !== null
                      ? `策略月 ${run.latestSignalPeriod}`
                      : '尚无已登记信号'}
                  </span>
                </div>
              </div>

              {/* Borderless Required-Events Checklist (pure checkCircle / clock ShellIcon, zero dots) */}
              {run.requiredEvents.length > 0 ? (
                <div className="rsi-m6-req-block" data-rsi-m6-required-events="">
                  <div className="rsi-editorial-subhead">
                    <h3>必经事件核验</h3>
                    <span className="rsi-editorial-meta rsi-num-inline">
                      已达 {run.requiredEvents.length - run.missingEvents.length} / {run.requiredEvents.length} 项
                    </span>
                  </div>
                  <div className="rsi-m6-req-list">
                    {run.requiredEvents.map((evKey) => {
                      const satisfied = !missingSet.has(evKey);
                      return (
                        <span key={evKey} className="rsi-m6-req-item" data-rsi-m6-event-item={evKey}>
                          <ShellIcon
                            name={satisfied ? 'checkCircle' : 'clock'}
                            className={satisfied ? 'ui-icon rsi-m6-icon-ok' : 'ui-icon rsi-m6-icon-muted'}
                          />
                          <span>{EVENT_LABELS[evKey] || evKey}</span>
                          <span className="rsi-m6-req-state" data-satisfied={satisfied ? 'true' : 'false'}>
                            {satisfied ? '已齐备' : '待登记'}
                          </span>
                        </span>
                      );
                    })}
                  </div>
                </div>
              ) : null}

              {/* Clean Gap / Reconciliation Alert — rendered ONLY when gaps exist */}
              {hasGaps ? (
                <div className="rsi-m6-gap-alert" data-rsi-m6-gap-alert="">
                  <div className="rsi-m6-gap-copy">
                    <span className="rsi-m6-gap-label">
                      <ShellIcon name="warning" className="ui-icon rsi-m6-icon-warn" />
                      <span>存在观察或对账缺口</span>
                    </span>
                    {run.missingPeriods.length > 0 ? (
                      <span data-rsi-m6-missing-periods="">
                        遗漏策略月：{run.missingPeriods.join('、')}
                      </span>
                    ) : null}
                    {run.missingReconciliationDays !== null && run.missingReconciliationDays > 0 ? (
                      <span className="rsi-num-inline">
                        缺少对账 {fmtNum(run.missingReconciliationDays)} 天
                      </span>
                    ) : null}
                    {run.missingEvents.length > 0 ? (
                      <span>
                        待补事件：{run.missingEvents.map((k) => EVENT_LABELS[k] || k).join('、')}
                      </span>
                    ) : null}
                  </div>
                  {run.state === 'paused' || run.state === 'stopped' || stopPaused ? (
                    <a className="rsi-editorial-link" href={controlsUrl}>
                      <span>停止与恢复</span>
                      <ShellIcon name="arrowRight" className="ui-icon" />
                    </a>
                  ) : null}
                </div>
              ) : null}

              {/* Hairline UTC Monthly Timeline */}
              {run.months.length > 0 ? (
                <div className="rsi-m6-month-list">
                  <div className="rsi-editorial-subhead">
                    <h3>逐月执行与对账流水</h3>
                    <span className="rsi-editorial-meta rsi-num-inline">{run.months.length} 个观察月</span>
                  </div>
                  {run.months.map((month) => (
                    <div
                      key={month.key}
                      className="rsi-m6-month-row"
                      data-rsi-m6-month={month.observationMonth}
                    >
                      <div className="rsi-m6-month-top">
                        <span className="rsi-editorial-title-row">
                          <span className="rsi-m6-month-title rsi-num-inline">
                            观察月（UTC） {month.observationMonth}
                          </span>
                          <span className="rsi-editorial-meta rsi-num-inline">
                            策略月 {month.strategyMonth}
                          </span>
                        </span>
                        {month.reconciled !== null ? (
                          <Badge tone={month.reconciled ? 'success' : 'warning'} size="sm">
                            {month.reconciled ? '当月已对账' : '当月对账未清'}
                          </Badge>
                        ) : null}
                      </div>

                      <div className="rsi-m6-stage-grid">
                        {month.stages.map((step) => (
                          <div
                            key={step.kind}
                            className="rsi-m6-stage-item"
                            data-stage-state={step.state}
                          >
                            <span className="rsi-m6-stage-head">
                              <ShellIcon name={stageIconName(step.state)} className={stageIconClass(step.state)} />
                              <span>{step.label}</span>
                            </span>
                            <span className="rsi-m6-stage-meta rsi-num-inline">{step.timestamp}</span>
                            <span className="rsi-m6-stage-meta rsi-ellipsis" data-tooltip={step.detail}>
                              {step.detail}
                            </span>
                          </div>
                        ))}
                      </div>

                      {month.extraNotes.length > 0 ? (
                        <span
                          className="rsi-editorial-meta rsi-ellipsis"
                          data-tooltip={month.extraNotes.join('；')}
                        >
                          附加记录：{month.extraNotes.join('；')}
                        </span>
                      ) : null}
                    </div>
                  ))}
                </div>
              ) : null}
            </div>
          );
        })
      )}
    </section>
  );
}
