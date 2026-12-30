import { useMemo } from 'react';
import { Badge, StateView, StatusBanner } from '../components';
import { ShellIcon } from '../icons';
import { usableEntries, type Entry, type Gap, type Snapshot } from '../rsi-model';
import '../styles/rsi-workbench-m5m7.css';

export interface RsiImprovementCardProps {
  snapshot: Snapshot;
  improveRecord?: Entry;
  correctRecord?: Entry;
}

export interface PeriodTargetDiff {
  period: string;
  before: number | null;
  after: number | null;
  delta: number | null;
}

export interface CostDeviationRow {
  recordId: string;
  period: string;
  cause: string;
  taxAndFees: number | null;
  priceDiff: number | null;
  fxChange: number | null;
  slippage: number | null;
  cashDifference: number | null;
}

export interface ImprovementSummaryModel {
  recordId: string;
  status: string;
  decision: string | null;
  activated: boolean;
  requiresRevalidation: boolean;
  reason: string;
  factor: string;
  beforeValue: number | null;
  afterValue: number | null;
  factorDelta: number | null;
  baselineId: string;
  candidateId: string;
  pairedPeriods: number | null;
  totalFees: number | null;
  totalSlippage: number | null;
  failureCount: number;
  deviations: CostDeviationRow[];
  periodDiffs: PeriodTargetDiff[];
  gaps: Gap[];
}

export interface CounterfactualReplayImpact {
  runId: string;
  firstDivergencePeriod: string | null;
  beforeTarget: number | null;
  afterTarget: number | null;
}

export interface CounterfactualSummaryModel {
  recordId: string;
  sourceRecordId: string;
  status: string;
  originalAt: string;
  correctedAt: string;
  field: string;
  period: string;
  beforeValue: number | null;
  afterValue: number | null;
  valueDelta: number | null;
  isolated: boolean;
  approved: boolean;
  affectedIds: string[];
  replays: CounterfactualReplayImpact[];
  reason: string;
  gaps: Gap[];
}

interface RawImproveResult {
  status?: string;
  gaps?: Gap[];
  decision?: string | null;
  activated?: boolean;
  requires_revalidation?: boolean;
  reason?: string;
  control?: {
    baseline_id?: string;
    candidate_id?: string;
    factor?: string;
    before?: number;
    after?: number;
    paired?: number;
    differences?: { period: string; before: number; after: number }[];
    simulation_pairs?: {
      period: string;
      approved_target: number;
      candidate_target: number;
    }[];
  };
  deviation?: {
    record_id?: string;
    period?: string;
    cause?: string;
    costs?: Record<string, string | number>;
    cash_difference?: string | number;
  }[];
  cost?: {
    fees?: number | string | null;
    slippage?: number | string | null;
  };
  failures?: string[];
}

interface RawCorrectResult {
  status?: string;
  gaps?: Gap[];
  record_id?: string;
  original_at?: string;
  corrected_at?: string;
  affected?: string[];
  first_difference?: {
    field?: string;
    period?: string;
    before?: number;
    after?: number;
  };
  replays?: {
    run_id?: string;
    first_difference?: {
      period?: string;
      before?: number;
      after?: number;
    } | null;
  }[];
  approved?: boolean;
  isolated?: boolean;
  reason?: string;
}

function toFinite(value: unknown): number | null {
  if (typeof value === 'number' && Number.isFinite(value)) return value;
  if (typeof value === 'string' && value.trim() !== '') {
    const parsed = Number(value);
    if (Number.isFinite(parsed)) return parsed;
  }
  return null;
}

function fmtNum(value: number | null, digits = 2): string {
  if (value === null || !Number.isFinite(value)) return '--';
  return value.toLocaleString('en-US', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

function fmtSigned(value: number | null, digits = 2, suffix = ''): string {
  if (value === null || !Number.isFinite(value)) return '--';
  const sign = value > 0 ? '+' : '';
  return `${sign}${value.toLocaleString('en-US', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })}${suffix}`;
}

function fmtPct(value: number | null, signed = false): string {
  if (value === null || !Number.isFinite(value)) return '--';
  const pct = value * 100;
  return signed ? fmtSigned(pct, 1, '%') : `${fmtNum(pct, 1)}%`;
}

function toneClass(value: number | null): string {
  if (value === null || value === 0) return 'rsi-num-muted';
  return value > 0 ? 'rsi-num-pos' : 'rsi-num-neg';
}

export function buildImprovementSummary(record: Entry | undefined): ImprovementSummaryModel | null {
  if (!record || record.action !== 'improve') return null;
  const raw = record.result as unknown as RawImproveResult;
  const control = raw.control ?? {};
  const beforeValue = toFinite(control.before);
  const afterValue = toFinite(control.after);
  const factorDelta =
    beforeValue !== null && afterValue !== null ? afterValue - beforeValue : null;

  const deviations: CostDeviationRow[] = (raw.deviation ?? []).map((item, idx) => {
    const costs = item.costs ?? {};
    return {
      recordId: item.record_id || `dev-${idx + 1}`,
      period: item.period || '--',
      cause: item.cause || '--',
      taxAndFees: toFinite(costs['税费']),
      priceDiff: toFinite(costs['成交价差']),
      fxChange: toFinite(costs['汇率变化']),
      slippage: toFinite(costs['滑点']),
      cashDifference: toFinite(item.cash_difference),
    };
  });

  const periodDiffs: PeriodTargetDiff[] = (control.differences ?? []).map((row) => {
    const before = toFinite(row.before);
    const after = toFinite(row.after);
    return {
      period: row.period || '--',
      before,
      after,
      delta: before !== null && after !== null ? after - before : null,
    };
  });

  return {
    recordId: record.id,
    status: raw.status || 'partial',
    decision: raw.decision ?? null,
    // Guardrail: M7 never auto-switches running versions.
    activated: raw.activated === true,
    requiresRevalidation: raw.requires_revalidation !== false,
    reason: raw.reason || '',
    factor: control.factor || 'threshold',
    beforeValue,
    afterValue,
    factorDelta,
    baselineId: control.baseline_id || '--',
    candidateId: control.candidate_id || '--',
    pairedPeriods: toFinite(control.paired),
    totalFees: toFinite(raw.cost?.fees),
    totalSlippage: toFinite(raw.cost?.slippage),
    failureCount: Array.isArray(raw.failures) ? raw.failures.length : 0,
    deviations,
    periodDiffs,
    gaps: Array.isArray(raw.gaps) ? raw.gaps : [],
  };
}

export function extractCounterfactualImpact(record: Entry | undefined): CounterfactualSummaryModel | null {
  if (!record || record.action !== 'correct') return null;
  const raw = record.result as unknown as RawCorrectResult;
  const diff = raw.first_difference ?? {};
  const beforeValue = toFinite(diff.before);
  const afterValue = toFinite(diff.after);

  return {
    recordId: record.id,
    sourceRecordId: raw.record_id || '--',
    status: raw.status || 'complete',
    originalAt: raw.original_at || '--',
    correctedAt: raw.corrected_at || record.created_at || '--',
    field: diff.field || '--',
    period: diff.period || '--',
    beforeValue,
    afterValue,
    valueDelta: beforeValue !== null && afterValue !== null ? afterValue - beforeValue : null,
    isolated: raw.isolated !== false,
    approved: raw.approved === true,
    affectedIds: Array.isArray(raw.affected) ? raw.affected : [],
    replays: (raw.replays ?? []).map((item, idx) => ({
      runId: item.run_id || `run-${idx + 1}`,
      firstDivergencePeriod: item.first_difference?.period ?? null,
      beforeTarget: toFinite(item.first_difference?.before),
      afterTarget: toFinite(item.first_difference?.after),
    })),
    reason: raw.reason || '',
    gaps: Array.isArray(raw.gaps) ? raw.gaps : [],
  };
}

const FACTOR_LABELS: Record<string, string> = {
  threshold: '策略触发阈值 (threshold)',
};

const DECISION_LABELS: Record<string, string> = {
  adopt: '建议采用（须重验）',
  reject: '拒绝候选',
};

export function RsiImprovementCard({
  snapshot,
  improveRecord,
  correctRecord,
}: RsiImprovementCardProps) {
  const entries = useMemo(() => usableEntries(snapshot), [snapshot]);
  const latestImprove = improveRecord ?? entries.find((row) => row.action === 'improve');
  const latestCorrect = correctRecord ?? entries.find((row) => row.action === 'correct');

  const improvement = useMemo(() => buildImprovementSummary(latestImprove), [latestImprove]);
  const counterfactual = useMemo(() => extractCounterfactualImpact(latestCorrect), [latestCorrect]);

  if (!improvement && !counterfactual) {
    return (
      <section className="rsi-m5m7-section" aria-label="M7 偏差归因与反事实复盘" data-rsi-m7-card="">
        <div className="rsi-m5m7-header">
          <div className="rsi-m5m7-title-group">
            <ShellIcon name="sliders" className="ui-icon" />
            <h2 className="rsi-m5m7-title">单因子改进审议与反事实更正视图</h2>
          </div>
        </div>
        <StateView variant="empty" title="暂无改进审议或反事实更正记录">
          完成模拟偏差审议（improve）或历史快照隔离更正（correct）后，将在此展示单因子参数对照、成本滑点归因与下游失效范围。
        </StateView>
      </section>
    );
  }

  return (
    <section className="rsi-m5m7-section" aria-label="M7 偏差归因与反事实复盘" data-rsi-m7-card="">
      {improvement ? (
        <div className="rsi-m5m7-subblock" data-rsi-m7-improvement="">
          <div className="rsi-m5m7-header">
            <div className="rsi-m5m7-title-group">
              <ShellIcon name="sliders" className="ui-icon" />
              <h2 className="rsi-m5m7-title">单因子候选改进对照</h2>
              <Badge
                tone={improvement.decision === 'adopt' ? 'info' : improvement.decision === 'reject' ? 'neutral' : 'warning'}
                size="sm"
              >
                {improvement.decision ? DECISION_LABELS[improvement.decision] || improvement.decision : '待补齐观察证据'}
              </Badge>
            </div>
            <Badge tone="neutral" size="sm" data-rsi-m7-activated-badge="">
              {improvement.activated ? 'activated: true' : 'activated: false · 未自动切换'}
            </Badge>
          </div>

          <StatusBanner
            tone={improvement.activated ? 'danger' : 'info'}
            title="安全护栏：未自动切换运行版本 (activated: false)"
            data-rsi-m7-guardrail=""
          >
            改进审议结论不会自动替换当前模拟或实盘版本；任何候选策略生效前均须完成独立复核、账户回测、重新冻结与模拟审批。
            {improvement.reason ? ` 复盘说明：${improvement.reason}` : ''}
          </StatusBanner>

          {improvement.gaps.length > 0 ? (
            <StatusBanner tone="warning" title="审议存在未决缺口">
              {improvement.gaps.map((g) => `${g.blocked}（${g.impact}）`).join('；')}
            </StatusBanner>
          ) : null}

          <div className="rsi-m7-diff-strip" data-rsi-m7-factor-diff="">
            <div className="rsi-m7-diff-cell">
              <span className="rsi-m7-diff-label">单一变动因子</span>
              <div className="rsi-m7-diff-value">
                <span>{FACTOR_LABELS[improvement.factor] || improvement.factor}</span>
              </div>
              <span
                className="rsi-m5m7-subtitle rsi-ellipsis"
                data-tooltip={`基准 ${improvement.baselineId} → 候选 ${improvement.candidateId}`}
              >
                {improvement.baselineId} → {improvement.candidateId}
              </span>
            </div>

            <div className="rsi-m7-diff-cell">
              <span className="rsi-m7-diff-label">参数变化 (before → after)</span>
              <div className="rsi-m7-diff-value">
                <span>{fmtNum(improvement.beforeValue, 4)}</span>
                <ShellIcon name="arrowRight" className="ui-icon" />
                <span>{fmtNum(improvement.afterValue, 4)}</span>
              </div>
              <span className={`rsi-num-inline ${toneClass(improvement.factorDelta)}`}>
                变动 {fmtSigned(improvement.factorDelta, 4)}
              </span>
            </div>

            <div className="rsi-m7-diff-cell">
              <span className="rsi-m7-diff-label">累计成本与滑点</span>
              <div className="rsi-m7-diff-value">
                <span>费用 {fmtNum(improvement.totalFees, 2)}</span>
              </div>
              <span className="rsi-m5m7-subtitle rsi-num-inline">
                滑点 {fmtNum(improvement.totalSlippage, 2)} · 失败记录 {fmtNum(improvement.failureCount, 0)}
              </span>
            </div>

            <div className="rsi-m7-diff-cell">
              <span className="rsi-m7-diff-label">配对期数 / 仓位分歧</span>
              <div className="rsi-m7-diff-value">
                <span>
                  {fmtNum(improvement.periodDiffs.length, 0)} / {fmtNum(improvement.pairedPeriods, 0)}
                </span>
              </div>
              <span className="rsi-m5m7-subtitle">相同输入快照严格配对</span>
            </div>
          </div>

          {improvement.deviations.length > 0 ? (
            <div className="rsi-m5m7-subblock">
              <div className="rsi-m5m7-subhead">
                <h3>成本与滑点偏差归因 ({improvement.deviations.length})</h3>
              </div>
              <div className="rsi-m5m7-table-scroll">
                <table className="rsi-m5m7-table" data-rsi-m7-cost-table="">
                  <thead>
                    <tr>
                      <th>记录</th>
                      <th>策略月</th>
                      <th>归因</th>
                      <th className="rsi-num">税费</th>
                      <th className="rsi-num">成交价差</th>
                      <th className="rsi-num">汇率变化</th>
                      <th className="rsi-num">滑点</th>
                      <th className="rsi-num">现金差额</th>
                    </tr>
                  </thead>
                  <tbody>
                    {improvement.deviations.map((row) => (
                      <tr key={row.recordId}>
                        <td>
                          <span className="rsi-ellipsis" data-tooltip={row.recordId}>
                            {row.recordId}
                          </span>
                        </td>
                        <td className="rsi-num-inline">{row.period}</td>
                        <td>
                          <span className="rsi-ellipsis" data-tooltip={row.cause}>
                            {row.cause}
                          </span>
                        </td>
                        <td className="rsi-num">{fmtNum(row.taxAndFees, 2)}</td>
                        <td className={`rsi-num ${toneClass(row.priceDiff)}`}>{fmtSigned(row.priceDiff, 2)}</td>
                        <td className={`rsi-num ${toneClass(row.fxChange)}`}>{fmtSigned(row.fxChange, 2)}</td>
                        <td className="rsi-num">{fmtNum(row.slippage, 2)}</td>
                        <td className={`rsi-num ${toneClass(row.cashDifference)}`}>
                          {fmtSigned(row.cashDifference, 2)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ) : null}

          {improvement.periodDiffs.length > 0 ? (
            <div className="rsi-m5m7-subblock">
              <div className="rsi-m5m7-subhead">
                <h3>逐期目标仓位变动 ({improvement.periodDiffs.length})</h3>
              </div>
              <div className="rsi-m5m7-table-scroll">
                <table className="rsi-m5m7-table" data-rsi-m7-period-table="">
                  <thead>
                    <tr>
                      <th>策略月</th>
                      <th className="rsi-num">原目标仓位</th>
                      <th className="rsi-num">候选目标仓位</th>
                      <th className="rsi-num">仓位变动</th>
                    </tr>
                  </thead>
                  <tbody>
                    {improvement.periodDiffs.map((row) => (
                      <tr key={row.period}>
                        <td className="rsi-num-inline">{row.period}</td>
                        <td className="rsi-num">{fmtPct(row.before)}</td>
                        <td className="rsi-num">{fmtPct(row.after)}</td>
                        <td className={`rsi-num ${toneClass(row.delta)}`}>{fmtPct(row.delta, true)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ) : null}
        </div>
      ) : null}

      {counterfactual ? (
        <div className="rsi-m5m7-subblock" data-rsi-m7-counterfactual="">
          <div className="rsi-m5m7-header">
            <div className="rsi-m5m7-title-group">
              <ShellIcon name="history" className="ui-icon" />
              <h2 className="rsi-m5m7-title">反事实历史更正影响 (correct)</h2>
              <Badge tone="warning" size="sm">
                {counterfactual.isolated ? '隔离快照 · 原 as_of 完好保留' : '快照状态待核'}
              </Badge>
            </div>
            <Badge tone="neutral" size="sm">
              {counterfactual.approved ? '已批准' : '未批准 · 仅作反事实评估'}
            </Badge>
          </div>

          <div className="rsi-m7-cf-grid">
            <div className="rsi-m7-cf-col">
              <span className="rsi-m7-diff-label">原 as_of 快照（完整保留，不可覆写）</span>
              <strong className="rsi-ellipsis" data-tooltip={counterfactual.sourceRecordId}>
                快照 {counterfactual.sourceRecordId}
              </strong>
              <span className="rsi-m5m7-subtitle rsi-num-inline">
                原始记录时间：{counterfactual.originalAt}
              </span>
              <span className="rsi-m5m7-subtitle">
                字段 {counterfactual.field} · 期间 {counterfactual.period} · 原值{' '}
                <strong className="rsi-num-inline">{fmtNum(counterfactual.beforeValue, 4)}</strong>
              </span>
            </div>

            <div className="rsi-m7-cf-col">
              <span className="rsi-m7-diff-label">修订后反事实快照（隔离保存）</span>
              <strong className="rsi-ellipsis" data-tooltip={counterfactual.recordId}>
                更正记录 {counterfactual.recordId}
              </strong>
              <span className="rsi-m5m7-subtitle rsi-num-inline">
                修订时间：{counterfactual.correctedAt}
              </span>
              <span className="rsi-m5m7-subtitle">
                更正值 <strong className="rsi-num-inline">{fmtNum(counterfactual.afterValue, 4)}</strong> · 差额{' '}
                <strong className={`rsi-num-inline ${toneClass(counterfactual.valueDelta)}`}>
                  {fmtSigned(counterfactual.valueDelta, 4)}
                </strong>
              </span>
            </div>
          </div>

          {counterfactual.replays.length > 0 ? (
            <div className="rsi-m5m7-subblock">
              <div className="rsi-m5m7-subhead">
                <h3>首次分歧日期对照 ({counterfactual.replays.length})</h3>
              </div>
              <div className="rsi-m5m7-table-scroll">
                <table className="rsi-m5m7-table" data-rsi-m7-cf-replays="">
                  <thead>
                    <tr>
                      <th>受影响复现版本</th>
                      <th>首次分歧期</th>
                      <th className="rsi-num">原仓位</th>
                      <th className="rsi-num">修订后仓位</th>
                    </tr>
                  </thead>
                  <tbody>
                    {counterfactual.replays.map((replay) => (
                      <tr key={replay.runId}>
                        <td>
                          <span className="rsi-ellipsis" data-tooltip={replay.runId}>
                            {replay.runId}
                          </span>
                        </td>
                        <td className="rsi-num-inline">
                          {replay.firstDivergencePeriod || '无仓位分歧'}
                        </td>
                        <td className="rsi-num">{fmtPct(replay.beforeTarget)}</td>
                        <td className="rsi-num">{fmtPct(replay.afterTarget)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ) : null}

          <div className="rsi-m5m7-subblock" data-rsi-m7-invalidated="">
            <div className="rsi-m5m7-subhead">
              <h3>失效下游记录与审批 ({counterfactual.affectedIds.length})</h3>
              <span className="rsi-m5m7-subtitle">下游结论须基于新快照重验，不可直接沿用</span>
            </div>
            {counterfactual.affectedIds.length > 0 ? (
              <div className="rsi-m7-affected-list">
                {counterfactual.affectedIds.map((id) => (
                  <span key={id} className="rsi-m7-affected-chip rsi-ellipsis" data-tooltip={`下游已失效，需重验：${id}`}>
                    <ShellIcon name="warning" className="ui-icon" />
                    <span>{id}</span>
                  </span>
                ))}
              </div>
            ) : (
              <span className="rsi-m5m7-subtitle">暂无下游依赖记录受本次更正影响。</span>
            )}
          </div>
        </div>
      ) : null}
    </section>
  );
}
