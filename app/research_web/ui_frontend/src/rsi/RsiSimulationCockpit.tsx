import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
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

export type RebalanceAction =
  | 'buy'
  | 'sell'
  | 'hold'
  | 'initial_entry'
  | 'await_signal'
  | 'paused_or_ended';

export interface RebalanceAdvisory {
  has_run: boolean;
  start_id: string | null;
  account: string | null;
  symbol: string | null;
  state: string;
  expired: boolean;
  as_of: string;
  signal_id: string | null;
  signal_period: string | null;
  signal_date: string | null;
  target_weight: number | null;
  actual_weight: number | null;
  drift_weight: number | null;
  nav: number | null;
  cash: number | null;
  position_value: number | null;
  max_order_value: number | null;
  suggested_trade_value: number | null;
  uncapped_trade_value: number | null;
  action: RebalanceAction;
  action_label: string;
  next_signal_date: string;
  days_to_next_signal: number;
  signal_stale: boolean;
  pending_count: number;
  reconciled: boolean;
  reconcile_required: boolean;
  limit_exceeded: boolean;
  expires_at: string | null;
  summary_note: string;
  source: 'backend' | 'client';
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
  invalidated?: boolean;
  pending?: string[];
  reconciled?: boolean;
  differences?: Record<string, unknown>;
  observation_complete?: boolean;
  sample_complete?: boolean;
  vehicle?: {
    symbol?: string;
    lot?: number;
    currency?: string;
  };
  ledger?: {
    cash?: number;
    positions?: Record<string, number>;
    price?: number;
    fx?: number;
    nav?: number;
    fees?: number;
    settlement?: number;
  };
  rebalance_advisory?: Partial<RebalanceAdvisory>;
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
    target_weight?: number;
    date?: string;
    cutoff?: string;
    created_at?: string;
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

const DRIFT_HOLD_TOLERANCE = 0.005;

const REBALANCE_ACTION_LABELS: Record<RebalanceAction, string> = {
  buy: '加仓',
  sell: '减仓',
  hold: '持仓不动',
  initial_entry: '待首笔建仓',
  await_signal: '等待月末信号',
  paused_or_ended: '已暂停或结束',
};

function finiteNum(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function roundTo(value: number, digits: number): number {
  const factor = 10 ** digits;
  return Math.round(value * factor) / factor;
}

function fmtSignedPct(value: number | null, digits = 1): string {
  if (value === null || !Number.isFinite(value)) return '--';
  const sign = value > 0 ? '+' : '';
  return `${sign}${(value * 100).toLocaleString('en-US', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })}%`;
}

function fmtSignedNum(value: number | null, digits = 2): string {
  if (value === null || !Number.isFinite(value)) return '--';
  const sign = value > 0 ? '+' : '';
  return `${sign}${value.toLocaleString('en-US', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })}`;
}

function parseAsOfUtc(nowIso?: string): { year: number; month: number; day: number; isoDate: string; epochMs: number } {
  let dt: Date;
  if (typeof nowIso === 'string' && nowIso.trim()) {
    const trimmed = nowIso.trim();
    const parsed =
      trimmed.length === 10 && trimmed[4] === '-' && trimmed[7] === '-'
        ? new Date(`${trimmed}T00:00:00Z`)
        : new Date(trimmed);
    dt = Number.isNaN(parsed.getTime()) ? new Date() : parsed;
  } else {
    dt = new Date();
  }
  const year = dt.getUTCFullYear();
  const month = dt.getUTCMonth() + 1;
  const day = dt.getUTCDate();
  const isoDate = `${String(year).padStart(4, '0')}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
  return { year, month, day, isoDate, epochMs: dt.getTime() };
}

function parsePeriodIndex(period: string | null | undefined): number | null {
  if (typeof period !== 'string' || period.length < 7 || period[4] !== '-') return null;
  const year = Number(period.slice(0, 4));
  const month = Number(period.slice(5, 7));
  if (!Number.isInteger(year) || !Number.isInteger(month) || month < 1 || month > 12) return null;
  return year * 12 + (month - 1);
}

function computeMonthEndSchedule(
  asOf: { year: number; month: number; day: number },
  signalPeriod: string | null,
): { nextSignalDate: string; daysToNextSignal: number; signalStale: boolean } {
  const asOfIdx = asOf.year * 12 + (asOf.month - 1);
  const sigIdx = parsePeriodIndex(signalPeriod);
  let targetYear = asOf.year;
  let targetMonth = asOf.month;
  if (sigIdx !== null && sigIdx >= asOfIdx) {
    const nextIdx = asOfIdx + 1;
    targetYear = Math.floor(nextIdx / 12);
    targetMonth = (nextIdx % 12) + 1;
  }
  // Day 0 of month (targetMonth) in 0-indexed JS Date UTC is last day of targetMonth (1-indexed)
  const monthEndMs = Date.UTC(targetYear, targetMonth, 0);
  const monthEndDt = new Date(monthEndMs);
  const nextSignalDate = `${String(monthEndDt.getUTCFullYear()).padStart(4, '0')}-${String(monthEndDt.getUTCMonth() + 1).padStart(2, '0')}-${String(monthEndDt.getUTCDate()).padStart(2, '0')}`;
  const asOfMidnightMs = Date.UTC(asOf.year, asOf.month - 1, asOf.day);
  const daysToNextSignal = Math.max(0, Math.round((monthEndMs - asOfMidnightMs) / 86_400_000));
  const signalStale = sigIdx !== null && asOfIdx - sigIdx > 1;
  return { nextSignalDate, daysToNextSignal, signalStale };
}

function isValidRebalanceAction(value: unknown): value is RebalanceAction {
  return typeof value === 'string' && Object.prototype.hasOwnProperty.call(REBALANCE_ACTION_LABELS, value);
}

export function buildClientRebalanceAdvisory(snapshot: Snapshot, nowIso?: string): RebalanceAdvisory {
  const asOf = parseAsOfUtc(nowIso);
  const runs = simulationRuns(snapshot);
  const activeRun = runs.find((run) => !run.ended) ?? runs[0] ?? null;
  const stopPaused = Boolean(
    snapshot.controls?.research_paused || snapshot.controls?.simulation_paused,
  );

  if (!activeRun) {
    const sched = computeMonthEndSchedule(asOf, null);
    return {
      has_run: false,
      start_id: null,
      account: null,
      symbol: null,
      state: 'none',
      expired: false,
      as_of: asOf.isoDate,
      signal_id: null,
      signal_period: null,
      signal_date: null,
      target_weight: null,
      actual_weight: null,
      drift_weight: null,
      nav: null,
      cash: null,
      position_value: null,
      max_order_value: null,
      suggested_trade_value: null,
      uncapped_trade_value: null,
      action: 'await_signal',
      action_label: REBALANCE_ACTION_LABELS.await_signal,
      next_signal_date: sched.nextSignalDate,
      days_to_next_signal: sched.daysToNextSignal,
      signal_stale: false,
      pending_count: 0,
      reconciled: false,
      reconcile_required: false,
      limit_exceeded: false,
      expires_at: null,
      summary_note: `尚未启动模拟运行，距下次月末复核（${sched.nextSignalDate}）还有 ${sched.daysToNextSignal} 天。`,
      source: 'client',
    };
  }

  const latestRes = activeRun.latest.result as unknown as RawSimResult;
  const backendAdv = latestRes.rebalance_advisory;
  const backendUsable =
    backendAdv &&
    typeof backendAdv === 'object' &&
    isValidRebalanceAction(backendAdv.action) &&
    typeof backendAdv.summary_note === 'string';

  if (backendUsable && !stopPaused) {
    const sigPeriod = typeof backendAdv.signal_period === 'string' ? backendAdv.signal_period : null;
    const sameDate = !nowIso || backendAdv.as_of === asOf.isoDate;
    const sched = sameDate && typeof backendAdv.next_signal_date === 'string' && typeof backendAdv.days_to_next_signal === 'number'
      ? {
          nextSignalDate: backendAdv.next_signal_date,
          daysToNextSignal: Math.max(0, backendAdv.days_to_next_signal),
          signalStale: Boolean(backendAdv.signal_stale),
        }
      : computeMonthEndSchedule(asOf, sigPeriod);
    const inactiveAction =
      backendAdv.action === 'paused_or_ended' || backendAdv.action === 'await_signal';
    return {
      has_run: backendAdv.has_run ?? true,
      start_id: typeof backendAdv.start_id === 'string' ? backendAdv.start_id : activeRun.id,
      account: typeof backendAdv.account === 'string' ? backendAdv.account : accountText(latestRes.account),
      symbol: typeof backendAdv.symbol === 'string' ? backendAdv.symbol : latestRes.vehicle?.symbol ?? null,
      state: typeof backendAdv.state === 'string' ? backendAdv.state : latestRes.state || 'unknown',
      expired: Boolean(backendAdv.expired),
      as_of: sameDate && typeof backendAdv.as_of === 'string' ? backendAdv.as_of : asOf.isoDate,
      signal_id: typeof backendAdv.signal_id === 'string' ? backendAdv.signal_id : null,
      signal_period: sigPeriod,
      signal_date: typeof backendAdv.signal_date === 'string' ? backendAdv.signal_date : null,
      target_weight: finiteNum(backendAdv.target_weight),
      actual_weight: finiteNum(backendAdv.actual_weight),
      drift_weight: finiteNum(backendAdv.drift_weight),
      nav: finiteNum(backendAdv.nav),
      cash: finiteNum(backendAdv.cash),
      position_value: finiteNum(backendAdv.position_value),
      max_order_value: finiteNum(backendAdv.max_order_value),
      suggested_trade_value: inactiveAction ? null : finiteNum(backendAdv.suggested_trade_value),
      uncapped_trade_value: finiteNum(backendAdv.uncapped_trade_value),
      action: backendAdv.action,
      action_label:
        typeof backendAdv.action_label === 'string'
          ? backendAdv.action_label
          : REBALANCE_ACTION_LABELS[backendAdv.action],
      next_signal_date: sched.nextSignalDate,
      days_to_next_signal: sched.daysToNextSignal,
      signal_stale: sched.signalStale,
      pending_count: typeof backendAdv.pending_count === 'number' ? backendAdv.pending_count : 0,
      reconciled: Boolean(backendAdv.reconciled),
      reconcile_required: Boolean(backendAdv.reconcile_required),
      limit_exceeded: inactiveAction ? false : Boolean(backendAdv.limit_exceeded),
      expires_at: typeof backendAdv.expires_at === 'string' ? backendAdv.expires_at : latestRes.expires_at ?? null,
      summary_note: backendAdv.summary_note,
      source: 'backend',
    };
  }

  // Deterministic client-side calculation matching backend simulation.py semantics
  const history = snapshot.records.filter(
    (row) =>
      row.current !== false &&
      ((row.action === 'start' && row.id === activeRun.id) ||
        (['event', 'reconcile', 'resume'].includes(row.action) && row.result.start_id === activeRun.id)),
  );

  let signalObj = latestRes.signal;
  let signalCreatedAt: string | null = null;
  if (!signalObj) {
    for (let i = history.length - 1; i >= 0; i -= 1) {
      const rowRes = history[i].result as unknown as RawSimResult;
      if (rowRes.signal && typeof rowRes.signal === 'object') {
        signalObj = rowRes.signal;
        signalCreatedAt = history[i].created_at;
        break;
      }
    }
  }

  const rawTarget = finiteNum(signalObj?.target_weight) ?? finiteNum(signalObj?.target);
  const targetWeight = rawTarget !== null && rawTarget >= 0 && rawTarget <= 1 ? rawTarget : null;
  const signalPeriod =
    typeof signalObj?.period === 'string' && signalObj.period.trim() ? signalObj.period.trim() : null;
  const signalId =
    typeof signalObj?.id === 'string' && signalObj.id.trim() ? signalObj.id.trim() : null;
  let signalDate: string | null = null;
  for (const cand of [signalObj?.date, signalObj?.cutoff, signalObj?.created_at, signalCreatedAt]) {
    if (typeof cand === 'string' && cand.trim().length >= 10) {
      signalDate = cand.trim().slice(0, 10);
      break;
    }
  }

  const sched = computeMonthEndSchedule(asOf, signalPeriod);
  const state = stopPaused && latestRes.state !== 'ended' ? 'paused' : latestRes.state || 'unknown';
  const expiresAt =
    typeof latestRes.expires_at === 'string' && latestRes.expires_at.trim()
      ? latestRes.expires_at.trim()
      : null;
  const expiresMs = expiresAt ? Date.parse(expiresAt) : Number.NaN;
  const expired = Number.isFinite(expiresMs) && asOf.epochMs >= expiresMs;
  const invalidated = Boolean(latestRes.invalidated);

  const pendingCount = Array.isArray(latestRes.pending) ? latestRes.pending.length : 0;
  const reconciled = Boolean(latestRes.reconciled);
  const hasDiffs =
    Boolean(latestRes.differences) && Object.keys(latestRes.differences ?? {}).length > 0;
  const reconcileRequired = !reconciled || pendingCount > 0 || hasDiffs;

  const rawLimit = finiteNum(latestRes.limits?.max_order_value);
  const maxOrderValue = rawLimit !== null && rawLimit > 0 ? rawLimit : null;

  const symbol =
    typeof latestRes.vehicle?.symbol === 'string' && latestRes.vehicle.symbol.trim()
      ? latestRes.vehicle.symbol.trim()
      : null;
  const accStr = accountText(latestRes.account);
  const account = accStr === '--' ? null : accStr;

  const ledger = latestRes.ledger ?? {};
  const cash = finiteNum(ledger.cash);
  const price = finiteNum(ledger.price);
  const rawFx = finiteNum(ledger.fx);
  const fx = rawFx !== null && rawFx > 0 ? rawFx : 1;
  const navRaw = finiteNum(ledger.nav);

  const rawPositions = ledger.positions && typeof ledger.positions === 'object' ? ledger.positions : {};
  const numericEntries = Object.entries(rawPositions).filter(
    ([, val]) => typeof val === 'number' && Number.isFinite(val),
  );
  const hasNonZeroPosition = numericEntries.some(([, qty]) => Math.abs(qty) > 0);

  let positionValue: number | null = null;
  if (!hasNonZeroPosition) {
    positionValue = 0;
  } else if (price !== null && price > 0) {
    const qty =
      symbol && Object.prototype.hasOwnProperty.call(rawPositions, symbol) && finiteNum(rawPositions[symbol]) !== null
        ? (finiteNum(rawPositions[symbol]) as number)
        : numericEntries.reduce((acc, [, q]) => acc + q, 0);
    positionValue = roundTo(qty * price * fx, 2);
  }

  let nav: number | null = null;
  if (navRaw !== null && navRaw > 0) {
    nav = roundTo(navRaw, 2);
  } else if (cash !== null && positionValue !== null && cash + positionValue > 0) {
    nav = roundTo(cash + positionValue, 2);
  }

  let actualWeight: number | null = null;
  if (hasNonZeroPosition) {
    if (nav !== null && nav > 0 && positionValue !== null && price !== null && price > 0) {
      actualWeight = roundTo(positionValue / nav, 6);
    }
  } else if ((nav !== null && nav > 0) || (cash !== null && cash > 0)) {
    actualWeight = 0;
  }

  const driftWeight =
    actualWeight !== null && targetWeight !== null ? roundTo(actualWeight - targetWeight, 6) : null;

  let uncappedTradeValue: number | null =
    targetWeight !== null && actualWeight !== null && nav !== null && nav > 0
      ? roundTo((targetWeight - actualWeight) * nav, 2)
      : null;

  let action: RebalanceAction;
  if (state !== 'running' || expired || invalidated) {
    action = 'paused_or_ended';
  } else if (targetWeight === null) {
    action = 'await_signal';
  } else if (actualWeight === null) {
    action = 'hold';
  } else if (Math.abs(driftWeight ?? 0) <= DRIFT_HOLD_TOLERANCE) {
    action = 'hold';
  } else if (actualWeight === 0 && targetWeight > DRIFT_HOLD_TOLERANCE) {
    action = 'initial_entry';
  } else if (targetWeight - actualWeight > DRIFT_HOLD_TOLERANCE) {
    action = 'buy';
  } else {
    action = 'sell';
  }

  let suggestedTradeValue: number | null = null;
  let limitExceeded = false;
  if (action === 'paused_or_ended' || action === 'await_signal') {
    suggestedTradeValue = null;
    limitExceeded = false;
  } else if (action === 'hold' && driftWeight !== null && Math.abs(driftWeight) <= DRIFT_HOLD_TOLERANCE) {
    suggestedTradeValue = 0;
    uncappedTradeValue = 0;
  } else if (uncappedTradeValue !== null) {
    limitExceeded = maxOrderValue !== null && Math.abs(uncappedTradeValue) > maxOrderValue + 1e-9;
    suggestedTradeValue =
      limitExceeded && maxOrderValue !== null
        ? roundTo(uncappedTradeValue > 0 ? maxOrderValue : -maxOrderValue, 2)
        : uncappedTradeValue;
  }

  const notes: string[] = [];
  if (action === 'paused_or_ended') {
    if (state === 'ended') {
      notes.push('本次模拟运行已结束，不再发起调仓。');
    } else if (expired || invalidated) {
      notes.push('模拟审批已过期或失效，仅允许善后回执与对账。');
    } else {
      notes.push('模拟运行已暂停，请先核清对账并恢复运行后再调仓。');
    }
  } else if (action === 'await_signal') {
    notes.push(`尚无已登记策略信号，距下次月末复核（${sched.nextSignalDate}）还有 ${sched.daysToNextSignal} 天。`);
  } else if (action === 'initial_entry') {
    notes.push(
      `目标仓位 ${fmtPct(targetWeight, 1)}，当前空仓，建议首笔建仓 ${fmtNum(suggestedTradeValue !== null ? Math.abs(suggestedTradeValue) : null, 2)}。`,
    );
  } else if (action === 'buy') {
    notes.push(
      `当前仓位 ${fmtPct(actualWeight, 1)} 低于目标 ${fmtPct(targetWeight, 1)}（偏离 ${fmtSignedPct(driftWeight, 1)}），建议加仓 ${fmtNum(suggestedTradeValue !== null ? Math.abs(suggestedTradeValue) : null, 2)}。`,
    );
  } else if (action === 'sell') {
    notes.push(
      `当前仓位 ${fmtPct(actualWeight, 1)} 高于目标 ${fmtPct(targetWeight, 1)}（偏离 ${fmtSignedPct(driftWeight, 1)}），建议减仓 ${fmtNum(suggestedTradeValue !== null ? Math.abs(suggestedTradeValue) : null, 2)}。`,
    );
  } else if (actualWeight === null) {
    notes.push(
      `目标仓位 ${fmtPct(targetWeight, 1)}，但持仓缺少最新价格，请先登记估值或对账后再核算偏离。`,
    );
  } else {
    notes.push(`当前仓位 ${fmtPct(actualWeight, 1)} 与目标 ${fmtPct(targetWeight, 1)} 一致，建议持仓不动。`);
  }

  if (limitExceeded && maxOrderValue !== null) {
    notes.push(`已触发单笔限额上限（${fmtNum(maxOrderValue, 2)}），建议按限额分笔执行。`);
  }
  if (pendingCount > 0) {
    notes.push(`存在 ${pendingCount} 笔在途委托待成交或结算。`);
  } else if (reconcileRequired) {
    notes.push('台账尚未完成最新逐日对账。');
  }
  if (sched.signalStale && signalPeriod) {
    notes.push(`信号期 ${signalPeriod} 已滞后超 1 个月，请复核当月信号。`);
  }

  return {
    has_run: true,
    start_id: activeRun.id,
    account,
    symbol,
    state,
    expired,
    as_of: asOf.isoDate,
    signal_id: signalId,
    signal_period: signalPeriod,
    signal_date: signalDate,
    target_weight: targetWeight,
    actual_weight: actualWeight,
    drift_weight: driftWeight,
    nav,
    cash,
    position_value: positionValue,
    max_order_value: maxOrderValue,
    suggested_trade_value: suggestedTradeValue,
    uncapped_trade_value: uncappedTradeValue,
    action,
    action_label: REBALANCE_ACTION_LABELS[action],
    next_signal_date: sched.nextSignalDate,
    days_to_next_signal: sched.daysToNextSignal,
    signal_stale: sched.signalStale,
    pending_count: pendingCount,
    reconciled,
    reconcile_required: reconcileRequired,
    limit_exceeded: limitExceeded,
    expires_at: expiresAt,
    summary_note: notes.join(''),
    source: 'client',
  };
}

export function formatRebalanceChecklistText(advisory: RebalanceAdvisory): string {
  const lines = [
    '【月度调仓提醒与仓位偏离清单】',
    `核对日期（UTC）：${advisory.as_of}`,
    `模拟账户：${advisory.account || '--'}（运行编号：${advisory.start_id || '--'} · 状态：${formatSimState(advisory.state)}）`,
    `标的载体：${advisory.symbol || '--'}`,
    `目标仓位：${fmtPct(advisory.target_weight, 1)}${advisory.signal_period ? `（信号期：${advisory.signal_period}）` : ''}`,
    `当前实盘仓位：${fmtPct(advisory.actual_weight, 1)}${advisory.nav !== null ? `（账户净值：${fmtNum(advisory.nav, 2)}）` : ''}`,
    `仓位偏离：${fmtSignedPct(advisory.drift_weight, 1)}`,
    `建议动作：${advisory.action_label}${
      advisory.suggested_trade_value !== null &&
      advisory.action !== 'paused_or_ended' &&
      advisory.action !== 'await_signal'
        ? `（建议金额：${fmtSignedNum(advisory.suggested_trade_value, 2)}）`
        : ''
    }`,
    `下次月末复核：${advisory.next_signal_date}（倒计时 ${advisory.days_to_next_signal} 天）`,
    `风险核验：在途委托 ${advisory.pending_count} 笔 · ${advisory.reconcile_required ? '待完成逐日对账' : '已完成逐日对账'}${advisory.limit_exceeded && advisory.max_order_value !== null ? ` · 已触发单笔限额 ${fmtNum(advisory.max_order_value, 2)}` : ''}${advisory.signal_stale ? ' · 信号已滞后' : ''}`,
    `执行提示：${advisory.summary_note}`,
  ];
  return lines.join('\n');
}

function advisoryActionToneClass(action: RebalanceAction): string {
  if (action === 'buy' || action === 'initial_entry') return 'rsi-m6-advisory-up';
  if (action === 'sell') return 'rsi-m6-advisory-down';
  if (action === 'paused_or_ended') return 'rsi-m6-advisory-warn';
  return 'rsi-m6-advisory-muted';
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
  const advisory = useMemo(() => buildClientRebalanceAdvisory(snapshot), [snapshot]);
  const [copyState, setCopyState] = useState<'idle' | 'copied' | 'unavailable'>('idle');
  const copyTimerRef = useRef<number | null>(null);

  const handleCopyChecklist = useCallback(async () => {
    const text = formatRebalanceChecklistText(advisory);
    let ok = false;
    try {
      if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(text);
        ok = true;
      } else if (typeof document !== 'undefined' && typeof document.execCommand === 'function') {
        const ta = document.createElement('textarea');
        ta.value = text;
        ta.setAttribute('readonly', '');
        ta.style.position = 'fixed';
        ta.style.opacity = '0';
        document.body.appendChild(ta);
        ta.select();
        ok = document.execCommand('copy');
        document.body.removeChild(ta);
      }
    } catch {
      ok = false;
    }
    setCopyState(ok ? 'copied' : 'unavailable');
    if (typeof window !== 'undefined') {
      if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
      copyTimerRef.current = window.setTimeout(() => {
        setCopyState('idle');
        copyTimerRef.current = null;
      }, 2200);
    }
  }, [advisory]);

  useEffect(() => {
    const cleanup = () => {
      if (copyTimerRef.current !== null && typeof window !== 'undefined') {
        window.clearTimeout(copyTimerRef.current);
      }
    };
    return cleanup;
  }, []);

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

      {/* Wave 10 V3 Borderless Monthly Rebalance Advisory & Position Drift Diagnostics */}
      <div className="rsi-m6-advisory-band" data-rsi-m6-rebalance-advisory="">
        <div className="rsi-editorial-subhead">
          <div className="rsi-m6-advisory-head-meta">
            <h3>月度调仓提醒与仓位偏离</h3>
            {advisory.has_run ? (
              <span
                className="rsi-editorial-meta rsi-num-inline rsi-ellipsis"
                data-tooltip={`账户 ${advisory.account || '--'} · 标的 ${advisory.symbol || '--'} · 核对日 ${advisory.as_of}`}
              >
                账户 {advisory.account || '--'}
                {advisory.symbol ? ` · ${advisory.symbol}` : ''}
                {` · UTC ${advisory.as_of}`}
              </span>
            ) : (
              <span className="rsi-editorial-meta rsi-num-inline">UTC {advisory.as_of}</span>
            )}
          </div>
          <Button
            size="sm"
            variant="ghost"
            onClick={handleCopyChecklist}
            data-rsi-m6-copy-advisory=""
          >
            <ShellIcon
              name={copyState === 'copied' ? 'check' : 'copy'}
              className={copyState === 'copied' ? 'ui-icon rsi-m6-icon-ok' : 'ui-icon'}
            />
            {copyState === 'copied'
              ? '已复制'
              : copyState === 'unavailable'
                ? '剪贴板不可用'
                : '复制调仓清单'}
          </Button>
        </div>

        <div className="rsi-editorial-kpi-grid" data-rsi-m6-advisory-kpis="">
          <div className="rsi-editorial-kpi" data-rsi-m6-advisory-target="">
            <span className="rsi-editorial-kpi-label">目标仓位</span>
            <div className="rsi-editorial-kpi-value">
              <span>{fmtPct(advisory.target_weight, 1)}</span>
            </div>
            <span
              className={
                advisory.signal_stale
                  ? 'rsi-editorial-kpi-sub rsi-num-inline rsi-m6-advisory-warn'
                  : 'rsi-editorial-kpi-sub rsi-num-inline'
              }
            >
              {advisory.signal_period
                ? `信号期 ${advisory.signal_period}${advisory.signal_stale ? ' · 已滞后' : ''}`
                : '等待月末信号'}
            </span>
          </div>

          <div className="rsi-editorial-kpi" data-rsi-m6-advisory-actual="">
            <span className="rsi-editorial-kpi-label">当前实盘仓位</span>
            <div className="rsi-editorial-kpi-value">
              <span>{fmtPct(advisory.actual_weight, 1)}</span>
            </div>
            <span className="rsi-editorial-kpi-sub rsi-num-inline">
              {advisory.nav !== null ? `账户净值 ${fmtNum(advisory.nav, 2)}` : '暂无实盘估值'}
            </span>
          </div>

          <div className="rsi-editorial-kpi" data-rsi-m6-advisory-drift="">
            <span className="rsi-editorial-kpi-label">仓位偏离 & 建议动作</span>
            <div className="rsi-editorial-kpi-value">
              <span className={advisoryActionToneClass(advisory.action)}>
                {fmtSignedPct(advisory.drift_weight, 1)}
              </span>
              <span className={`rsi-m6-advisory-action ${advisoryActionToneClass(advisory.action)}`}>
                {advisory.action_label}
              </span>
            </div>
            <span
              className={
                advisory.limit_exceeded
                  ? 'rsi-editorial-kpi-sub rsi-num-inline rsi-m6-advisory-warn rsi-ellipsis'
                  : 'rsi-editorial-kpi-sub rsi-num-inline rsi-ellipsis'
              }
              data-tooltip={
                advisory.suggested_trade_value !== null &&
                advisory.action !== 'hold' &&
                advisory.action !== 'await_signal' &&
                advisory.action !== 'paused_or_ended'
                  ? `建议调仓金额 ${fmtSignedNum(advisory.suggested_trade_value, 2)}${advisory.limit_exceeded && advisory.max_order_value !== null ? `（已按单笔限额 ${fmtNum(advisory.max_order_value, 2)} 截断）` : ''}`
                  : advisory.action === 'hold'
                    ? '偏离在容差内，维持现有仓位'
                    : '暂不生成调仓金额'
              }
            >
              {advisory.suggested_trade_value !== null &&
              advisory.action !== 'hold' &&
              advisory.action !== 'await_signal' &&
              advisory.action !== 'paused_or_ended'
                ? `建议 ${fmtSignedNum(advisory.suggested_trade_value, 2)}${advisory.limit_exceeded ? ' · 触发限额' : ''}`
                : advisory.action === 'hold'
                  ? '偏离在容差内'
                  : '暂不生成调仓金额'}
            </span>
          </div>

          <div className="rsi-editorial-kpi" data-rsi-m6-advisory-countdown="">
            <span className="rsi-editorial-kpi-label">下次月末复核倒计时</span>
            <div className="rsi-editorial-kpi-value">
              <span>{fmtNum(advisory.days_to_next_signal)}</span>
              <span className="rsi-editorial-kpi-unit">天</span>
            </div>
            <span className="rsi-editorial-kpi-sub rsi-num-inline">
              复核日 {advisory.next_signal_date}
            </span>
          </div>
        </div>

        <div
          className="rsi-m6-advisory-note"
          data-rsi-m6-advisory-note=""
          data-tone={
            advisory.limit_exceeded ||
            advisory.signal_stale ||
            advisory.reconcile_required ||
            advisory.action === 'paused_or_ended'
              ? 'warn'
              : advisory.has_run
                ? 'ok'
                : 'muted'
          }
        >
          <ShellIcon
            name={
              advisory.limit_exceeded ||
              advisory.signal_stale ||
              advisory.reconcile_required ||
              advisory.action === 'paused_or_ended'
                ? 'warning'
                : advisory.has_run
                  ? 'checkCircle'
                  : 'info'
            }
            className={
              advisory.limit_exceeded ||
              advisory.signal_stale ||
              advisory.reconcile_required ||
              advisory.action === 'paused_or_ended'
                ? 'ui-icon rsi-m6-icon-warn'
                : advisory.has_run
                  ? 'ui-icon rsi-m6-icon-ok'
                  : 'ui-icon rsi-m6-icon-muted'
            }
          />
          <span className="rsi-ellipsis" data-tooltip={advisory.summary_note}>
            {advisory.summary_note}
          </span>
        </div>
      </div>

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
