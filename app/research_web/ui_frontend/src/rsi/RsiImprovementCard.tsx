import { useMemo } from 'react';
import { Badge, StateView, StatusBanner } from '../components';
import { ShellIcon } from '../icons';
import { usableEntries, type Entry, type Gap, type Snapshot } from '../rsi-model';
import '../styles/rsi-workbench-m5m7.css';
import '../styles/rsi-m6m7-editorial.css';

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
  cumulativeCashDeviation: number | null;
  causeCategories: string[];
  failureCount: number;
  failures: string[];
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

function fmtShortStamp(iso: string): string {
  if (!iso || iso === '--') return '--';
  return iso.length >= 16 ? iso.slice(0, 16).replace('T', ' ') : iso;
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

  const cashDiffValues = deviations
    .map((row) => row.cashDifference)
    .filter((v): v is number => v !== null && Number.isFinite(v));
  const cumulativeCashDeviation =
    cashDiffValues.length > 0 ? cashDiffValues.reduce((sum, v) => sum + v, 0) : null;

  const causeSet = new Set<string>();
  for (const row of deviations) {
    if (!row.cause || row.cause === '--') continue;
    for (const part of row.cause.split(/[、,，;；]/)) {
      const cleaned = part.trim();
      if (cleaned) causeSet.add(cleaned);
    }
  }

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

  const failures = Array.isArray(raw.failures)
    ? raw.failures.filter((item): item is string => typeof item === 'string' && item.trim().length > 0)
    : [];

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
    cumulativeCashDeviation,
    causeCategories: Array.from(causeSet),
    failureCount: failures.length,
    failures,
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
  threshold: '策略触发阈值',
  window: '滚动窗口期数',
  reduction: '触发减仓幅度',
  top_k: '轮动持仓数量',
  pct_threshold: '分位触发阈值',
};

const DECISION_LABELS: Record<string, string> = {
  adopt: '建议采用 · 须重验',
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
      <section
        className="rsi-m5m7-section rsi-m7-editorial"
        aria-label="M7 偏差归因与反事实复盘"
        data-rsi-m7-card=""
      >
        <div className="rsi-editorial-head">
          <div className="rsi-editorial-title-row">
            <ShellIcon name="sliders" className="ui-icon" />
            <h2 className="rsi-editorial-title">持续复盘与单因子改进</h2>
          </div>
        </div>
        <StateView variant="empty" title="暂无改进审议或反事实更正记录">
          完成模拟偏差审议或历史快照隔离更正后，将在此展示累计偏差归因、单因子版本对照与下游失效范围。
        </StateView>
      </section>
    );
  }

  return (
    <section
      className="rsi-m5m7-section rsi-m7-editorial"
      aria-label="M7 偏差归因与反事实复盘"
      data-rsi-m7-card=""
    >
      {improvement ? (
        <div className="rsi-m7-block" data-rsi-m7-improvement="">
          {/* Editorial Header */}
          <div className="rsi-editorial-head">
            <div className="rsi-editorial-title-row">
              <ShellIcon name="sliders" className="ui-icon" />
              <h2 className="rsi-editorial-title">单因子改进审议</h2>
              <Badge
                tone={
                  improvement.decision === 'adopt'
                    ? 'info'
                    : improvement.decision === 'reject'
                      ? 'neutral'
                      : 'warning'
                }
                size="sm"
              >
                {improvement.decision
                  ? DECISION_LABELS[improvement.decision] || improvement.decision
                  : '待补齐观察证据'}
              </Badge>
            </div>
            <Badge
              tone={improvement.activated ? 'danger' : 'neutral'}
              size="sm"
              data-rsi-m7-activated-badge=""
            >
              {improvement.activated ? '已激活 · activated: true' : '未自动切换 · activated: false'}
            </Badge>
          </div>

          <StatusBanner
            tone={improvement.activated ? 'danger' : 'info'}
            title="安全护栏：未自动切换运行版本（activated: false）"
            data-rsi-m7-guardrail=""
          >
            改进审议结论不会自动替换当前模拟或实盘版本；候选策略生效前须重新完成独立复核、账户回测、条件冻结与模拟审批。
            {improvement.reason ? ` 复盘说明：${improvement.reason}` : ''}
          </StatusBanner>

          {improvement.gaps.length > 0 ? (
            <StatusBanner tone="warning" title="审议存在未决缺口">
              {improvement.gaps.map((g) => `${g.blocked}（${g.impact}）`).join('；')}
            </StatusBanner>
          ) : null}

          {/* 4-Column Elevated Editorial KPI Strip (--text-3xl) */}
          <div className="rsi-editorial-kpi-grid" data-rsi-m7-factor-diff="">
            <div className="rsi-editorial-kpi">
              <span className="rsi-editorial-kpi-label">累计偏差</span>
              <div className="rsi-editorial-kpi-value" data-rsi-m7-cumulative-deviation="">
                <span className={toneClass(improvement.cumulativeCashDeviation)}>
                  {fmtSigned(improvement.cumulativeCashDeviation, 2)}
                </span>
              </div>
              <span className="rsi-editorial-kpi-sub rsi-num-inline">
                费用 {fmtNum(improvement.totalFees, 2)} · 滑点 {fmtNum(improvement.totalSlippage, 2)}
              </span>
            </div>

            <div className="rsi-editorial-kpi">
              <span className="rsi-editorial-kpi-label">根因分类</span>
              <div className="rsi-editorial-kpi-value" data-rsi-m7-cause-count="">
                <span>{improvement.causeCategories.length > 0 ? fmtNum(improvement.causeCategories.length, 0) : '--'}</span>
                {improvement.causeCategories.length > 0 ? (
                  <span className="rsi-editorial-kpi-unit">类</span>
                ) : null}
              </div>
              <span
                className="rsi-editorial-kpi-sub rsi-ellipsis"
                data-tooltip={
                  improvement.causeCategories.length > 0
                    ? improvement.causeCategories.join('、')
                    : '暂无偏差归因记录'
                }
              >
                {improvement.causeCategories.length > 0
                  ? improvement.causeCategories.join('、')
                  : '--'}
              </span>
            </div>

            <div className="rsi-editorial-kpi">
              <span className="rsi-editorial-kpi-label">受影响记录</span>
              <div className="rsi-editorial-kpi-value" data-rsi-m7-affected-count="">
                <span>
                  {improvement.pairedPeriods !== null || improvement.periodDiffs.length > 0
                    ? fmtNum(improvement.periodDiffs.length, 0)
                    : '--'}
                </span>
                {improvement.pairedPeriods !== null ? (
                  <span className="rsi-editorial-kpi-unit">/ {fmtNum(improvement.pairedPeriods, 0)} 期</span>
                ) : null}
              </div>
              <span className="rsi-editorial-kpi-sub rsi-num-inline">
                偏差明细 {fmtNum(improvement.deviations.length, 0)} 条 · 失败 {fmtNum(improvement.failureCount, 0)} 条
              </span>
            </div>

            <div className="rsi-editorial-kpi">
              <span className="rsi-editorial-kpi-label">改进版本对照</span>
              <div className="rsi-editorial-kpi-value">
                <span>{fmtNum(improvement.beforeValue, 4)}</span>
                <ShellIcon name="arrowRight" className="ui-icon" />
                <span>{fmtNum(improvement.afterValue, 4)}</span>
              </div>
              <span
                className="rsi-editorial-kpi-sub rsi-num-inline rsi-ellipsis"
                data-tooltip={`${FACTOR_LABELS[improvement.factor] || improvement.factor} · ${improvement.baselineId} → ${improvement.candidateId}`}
              >
                <span className={toneClass(improvement.factorDelta)}>
                  {fmtSigned(improvement.factorDelta, 4)}
                </span>{' '}
                · {FACTOR_LABELS[improvement.factor] || improvement.factor}
              </span>
            </div>
          </div>

          {/* Structured 2-Column Hairline Attribution Overview */}
          <div className="rsi-m7-attr-grid" data-rsi-m7-attribution-summary="">
            <div className="rsi-m7-attr-row">
              <span className="rsi-m7-attr-key">偏差幅度</span>
              <span
                className={`rsi-m7-attr-val rsi-num-inline ${toneClass(improvement.cumulativeCashDeviation)}`}
              >
                {fmtSigned(improvement.cumulativeCashDeviation, 2)}
              </span>
            </div>

            <div className="rsi-m7-attr-row">
              <span className="rsi-m7-attr-key">归因原因</span>
              <span
                className="rsi-m7-attr-val rsi-ellipsis"
                data-tooltip={
                  improvement.causeCategories.length > 0
                    ? improvement.causeCategories.join('、')
                    : '--'
                }
              >
                {improvement.causeCategories.length > 0
                  ? improvement.causeCategories.join('、')
                  : '--'}
              </span>
            </div>

            <div className="rsi-m7-attr-row">
              <span className="rsi-m7-attr-key">对照基线</span>
              <span
                className="rsi-m7-attr-val rsi-num-inline rsi-ellipsis"
                data-tooltip={`基准 ${improvement.baselineId} → 候选 ${improvement.candidateId}`}
              >
                {improvement.baselineId} → {improvement.candidateId}
              </span>
            </div>

            <div className="rsi-m7-attr-row">
              <span className="rsi-m7-attr-key">受影响历史记录</span>
              <span className="rsi-m7-attr-val rsi-num-inline">
                {improvement.deviations.length > 0 || improvement.periodDiffs.length > 0
                  ? `偏差 ${fmtNum(improvement.deviations.length, 0)} 条 · 仓位分歧 ${fmtNum(improvement.periodDiffs.length, 0)} 期`
                  : '--'}
              </span>
            </div>

            <div className="rsi-m7-attr-row">
              <span className="rsi-m7-attr-key">改进成本与失败记录</span>
              <span
                className="rsi-m7-attr-val rsi-num-inline rsi-ellipsis"
                data-tooltip={
                  improvement.failures.length > 0
                    ? `失败明细：${improvement.failures.join('；')}`
                    : `费用 ${fmtNum(improvement.totalFees, 2)} · 滑点 ${fmtNum(improvement.totalSlippage, 2)} · 失败 ${fmtNum(improvement.failureCount, 0)} 条`
                }
              >
                费用 {fmtNum(improvement.totalFees, 2)} · 滑点 {fmtNum(improvement.totalSlippage, 2)} · 失败{' '}
                {fmtNum(improvement.failureCount, 0)}
              </span>
            </div>

            <div className="rsi-m7-attr-row">
              <span className="rsi-m7-attr-key">单一变动因子</span>
              <span className="rsi-m7-attr-val rsi-ellipsis" data-tooltip={improvement.factor}>
                {FACTOR_LABELS[improvement.factor] || improvement.factor}
              </span>
            </div>
          </div>

          {improvement.deviations.length > 0 ? (
            <div className="rsi-m7-table-block">
              <div className="rsi-editorial-subhead">
                <h3>成本与滑点偏差明细</h3>
                <span className="rsi-editorial-meta rsi-num-inline">
                  {improvement.deviations.length} 条记录
                </span>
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
                        <td className={`rsi-num ${toneClass(row.priceDiff)}`}>
                          {fmtSigned(row.priceDiff, 2)}
                        </td>
                        <td className={`rsi-num ${toneClass(row.fxChange)}`}>
                          {fmtSigned(row.fxChange, 2)}
                        </td>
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
            <div className="rsi-m7-table-block">
              <div className="rsi-editorial-subhead">
                <h3>逐期目标仓位对照</h3>
                <span className="rsi-editorial-meta rsi-num-inline">
                  {improvement.periodDiffs.length} 个策略月
                </span>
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
                        <td className={`rsi-num ${toneClass(row.delta)}`}>
                          {fmtPct(row.delta, true)}
                        </td>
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
        <div
          className={`rsi-m7-block ${improvement ? 'rsi-m7-block-separated' : ''}`}
          data-rsi-m7-counterfactual=""
        >
          <div className="rsi-editorial-head">
            <div className="rsi-editorial-title-row">
              <ShellIcon name="history" className="ui-icon" />
              <h2 className="rsi-editorial-title">反事实历史更正影响</h2>
              <Badge tone="warning" size="sm">
                {counterfactual.isolated ? '隔离快照 · 原时点完好保留' : '快照状态待核'}
              </Badge>
            </div>
            <Badge tone="neutral" size="sm">
              {counterfactual.approved ? '已批准' : '未批准 · 仅作反事实评估'}
            </Badge>
          </div>

          {counterfactual.reason ? (
            <p className="rsi-editorial-meta">更正原因：{counterfactual.reason}</p>
          ) : null}

          {/* Borderless 2-Column Counterfactual Comparison */}
          <div className="rsi-m7-cf-compare">
            <div className="rsi-m7-cf-side">
              <span className="rsi-editorial-kpi-label">原时点快照（完整保留，不可覆写）</span>
              <span className="rsi-m7-cf-num">{fmtNum(counterfactual.beforeValue, 4)}</span>
              <span className="rsi-editorial-meta rsi-ellipsis" data-tooltip={counterfactual.sourceRecordId}>
                快照 {counterfactual.sourceRecordId} · 字段 {counterfactual.field} · 期间 {counterfactual.period}
              </span>
              <span className="rsi-editorial-meta rsi-num-inline">
                原始记录时间 {fmtShortStamp(counterfactual.originalAt)}
              </span>
            </div>

            <div className="rsi-m7-cf-side">
              <span className="rsi-editorial-kpi-label">修订后反事实快照（隔离保存）</span>
              <div className="rsi-editorial-kpi-value">
                <span className="rsi-m7-cf-num">{fmtNum(counterfactual.afterValue, 4)}</span>
                <span className={`rsi-editorial-kpi-unit ${toneClass(counterfactual.valueDelta)}`}>
                  差额 {fmtSigned(counterfactual.valueDelta, 4)}
                </span>
              </div>
              <span className="rsi-editorial-meta rsi-ellipsis" data-tooltip={counterfactual.recordId}>
                更正记录 {counterfactual.recordId}
              </span>
              <span className="rsi-editorial-meta rsi-num-inline">
                修订时间 {fmtShortStamp(counterfactual.correctedAt)}
              </span>
            </div>
          </div>

          {counterfactual.replays.length > 0 ? (
            <div className="rsi-m7-table-block">
              <div className="rsi-editorial-subhead">
                <h3>首次分歧期对照</h3>
                <span className="rsi-editorial-meta rsi-num-inline">
                  {counterfactual.replays.length} 个复现版本
                </span>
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

          <div className="rsi-m7-table-block" data-rsi-m7-invalidated="">
            <div className="rsi-editorial-subhead">
              <h3>失效下游记录与审批</h3>
              <span className="rsi-editorial-meta">
                共 {counterfactual.affectedIds.length} 项 · 下游结论须基于新快照重验
              </span>
            </div>
            {counterfactual.affectedIds.length > 0 ? (
              <div className="rsi-m7-affected-rows">
                {counterfactual.affectedIds.map((id) => (
                  <span
                    key={id}
                    className="rsi-m7-affected-entry"
                    data-tooltip={`下游已失效，需重验：${id}`}
                  >
                    <ShellIcon name="warning" className="ui-icon rsi-m6-icon-warn" />
                    <span className="rsi-m7-affected-id rsi-ellipsis">{id}</span>
                    <span className="rsi-m7-affected-status">需重验</span>
                  </span>
                ))}
              </div>
            ) : (
              <span className="rsi-editorial-meta">暂无下游依赖记录受本次更正影响。</span>
            )}
          </div>
        </div>
      ) : null}
    </section>
  );
}
