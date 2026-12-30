import { useMemo, useState } from 'react';
import { Badge, Button, SegmentedControl, StateView, StatusBanner, type Tone } from '../components';
import '../styles/rsi-workbench-m2m4.css';

export interface ReproductionPeriod {
  period: string;
  window_start?: string;
  cutoff?: string;
  version?: string;
  pb?: number | null;
  rank?: number | null;
  percentile?: number | null;
  triggered?: boolean;
  target?: number | null;
  effective?: string;
}

export interface ReproductionRun {
  id: string;
  variant: 'original' | 'migration' | 'innovation' | string;
  status: 'complete' | 'partial' | 'blocked' | string;
  source_market?: string;
  target_market?: string | null;
  input_market?: string;
  sample_market_proxy?: boolean;
  sample_use?: string;
  parameters?: {
    market?: string;
    threshold?: number;
    window?: number;
    reduction?: number;
    [key: string]: unknown;
  };
  tolerance?: { absolute?: number; relative?: number };
  periods?: ReproductionPeriod[];
  created_at?: string;
  gaps?: Array<{ completed: string; blocked: string; impact: string; resume: string }>;
}

export interface CompareParameterDifference {
  run_id: string;
  changes: Record<string, [unknown, unknown]>;
}

export interface CompareImpactRow {
  period: string;
  run_id: string;
  fields: string[];
  values: Record<string, [unknown, unknown]>;
  action_changed?: boolean;
}

export interface CompareVersionMeta {
  variant: string;
  input_market?: string;
  sample_market_proxy?: boolean;
  sample_use?: string;
  parameters?: Record<string, unknown>;
  tolerance?: { absolute?: number; relative?: number };
  coverage_id?: string;
}

export interface ReproductionCompareResult {
  status?: string;
  run_ids: string[];
  first_difference: string | null;
  reason?: string;
  parameter_differences?: CompareParameterDifference[];
  impact?: CompareImpactRow[];
  versions?: CompareVersionMeta[];
  effectiveness?: string;
}

export interface RsiReproductionCompareProps {
  runs: readonly ReproductionRun[];
  comparison?: ReproductionCompareResult | null;
  loading?: boolean;
  error?: string;
  onRetry?: () => void;
  onTriggerCompare?: (runIds: string[]) => void;
}

const PARAM_LABELS: Record<string, string> = {
  market: '标的',
  threshold: '触发分位',
  window: '滚动窗口',
  reduction: '减仓幅度',
};

const DIFF_FIELD_LABELS: Record<string, string> = {
  period: '覆盖期次',
  cutoff: '截止时点',
  window_start: '窗口起点',
  version: '数据版本',
  pb: 'PB 数值',
  rank: '分位排名',
  percentile: 'PB 分位',
  triggered: '触发状态',
  target: '目标仓位',
  effective: '生效时点',
};

const VARIANT_ORDER: Record<string, number> = {
  original: 0,
  migration: 1,
  innovation: 2,
};

export function variantDisplayMeta(
  run: Pick<ReproductionRun, 'variant' | 'input_market' | 'target_market' | 'parameters'>,
): { key: string; title: string; badgeTone: Tone } {
  if (run.variant === 'original') {
    const market = run.parameters?.market || run.input_market || 'H00922.CSI';
    return { key: 'original', title: `${market} 原版`, badgeTone: 'neutral' };
  }
  if (run.variant === 'migration') {
    const market = run.target_market || run.parameters?.market || run.input_market || 'HSSCSOY';
    return { key: 'migration', title: `${market} 迁移`, badgeTone: 'info' };
  }
  if (run.variant === 'innovation') {
    return { key: 'innovation', title: '创新版', badgeTone: 'warning' };
  }
  return { key: run.variant || 'custom', title: run.variant || '未知版本', badgeTone: 'neutral' };
}

export function formatTargetPct(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  return `${(value * 100).toFixed(1)}%`;
}

export function formatSignedDeltaPct(delta: number | null | undefined): string {
  if (typeof delta !== 'number' || !Number.isFinite(delta)) return '--';
  const pct = delta * 100;
  if (Math.abs(pct) < 1e-9) return '0.0%';
  return `${pct > 0 ? '+' : ''}${pct.toFixed(1)}%`;
}

function formatParamValue(key: string, value: unknown): string {
  if (value === null || value === undefined || value === '') return '--';
  if (key === 'threshold' || key === 'reduction') {
    return typeof value === 'number' && Number.isFinite(value) ? `${(value * 100).toFixed(0)}%` : String(value);
  }
  if (key === 'window') {
    return typeof value === 'number' && Number.isFinite(value) ? `${value} 月` : String(value);
  }
  return String(value);
}

export function translateDiffFields(fields: readonly string[]): string {
  if (!fields.length) return '--';
  return fields.map((f) => DIFF_FIELD_LABELS[f] || f).join('、');
}

export interface PeriodCompareRow {
  period: string;
  baselineTarget: number | null;
  baselineTriggered: boolean | null;
  targetsByRunId: Record<string, number | null>;
  deltasByRunId: Record<string, number | null>;
  triggeredByRunId: Record<string, boolean | null>;
  diffFields: string[];
  actionChanged: boolean;
  isFirstDivergence: boolean;
}

export interface VersionComparisonModel {
  orderedRuns: ReproductionRun[];
  baselineRun: ReproductionRun | null;
  firstDivergencePeriod: string | null;
  firstDivergenceCause: string;
  paramDiffsByRunId: Record<string, Array<{ key: string; label: string; before: string; after: string }>>;
  rows: PeriodCompareRow[];
  divergentCount: number;
  actionChangedCount: number;
}

export function computeVersionComparisonModel(
  runs: readonly ReproductionRun[],
  comparison?: ReproductionCompareResult | null,
): VersionComparisonModel {
  const orderedRuns = [...runs].sort((a, b) => {
    const orderA = VARIANT_ORDER[a.variant] ?? 99;
    const orderB = VARIANT_ORDER[b.variant] ?? 99;
    if (orderA !== orderB) return orderA - orderB;
    return a.id.localeCompare(b.id);
  });

  const baselineId = comparison?.run_ids?.[0];
  const baselineRun =
    (baselineId ? orderedRuns.find((r) => r.id === baselineId) : null) ||
    orderedRuns.find((r) => r.variant === 'original') ||
    orderedRuns[0] ||
    null;

  const paramDiffsByRunId: VersionComparisonModel['paramDiffsByRunId'] = {};
  if (comparison?.parameter_differences?.length) {
    for (const diff of comparison.parameter_differences) {
      paramDiffsByRunId[diff.run_id] = Object.entries(diff.changes || {}).map(([key, [before, after]]) => ({
        key,
        label: PARAM_LABELS[key] || key,
        before: formatParamValue(key, before),
        after: formatParamValue(key, after),
      }));
    }
  } else if (baselineRun) {
    const baseParams = baselineRun.parameters || {};
    for (const run of orderedRuns) {
      if (run.id === baselineRun.id) continue;
      const runParams = run.parameters || {};
      const keys = Array.from(new Set([...Object.keys(baseParams), ...Object.keys(runParams)]));
      const changes: Array<{ key: string; label: string; before: string; after: string }> = [];
      for (const key of keys) {
        if (baseParams[key] !== runParams[key]) {
          changes.push({
            key,
            label: PARAM_LABELS[key] || key,
            before: formatParamValue(key, baseParams[key]),
            after: formatParamValue(key, runParams[key]),
          });
        }
      }
      paramDiffsByRunId[run.id] = changes;
    }
  }

  const periodMaps = new Map<string, Map<string, ReproductionPeriod>>();
  const allPeriods = new Set<string>();
  for (const run of orderedRuns) {
    const map = new Map<string, ReproductionPeriod>();
    for (const p of run.periods || []) {
      map.set(p.period, p);
      allPeriods.add(p.period);
    }
    periodMaps.set(run.id, map);
  }

  const impactByPeriod = new Map<string, { fields: Set<string>; actionChanged: boolean }>();
  for (const imp of comparison?.impact || []) {
    const existing = impactByPeriod.get(imp.period) || { fields: new Set<string>(), actionChanged: false };
    for (const f of imp.fields || []) existing.fields.add(f);
    if (imp.action_changed) existing.actionChanged = true;
    impactByPeriod.set(imp.period, existing);
    allPeriods.add(imp.period);
  }

  const sortedPeriods = Array.from(allPeriods).sort();
  let derivedFirstPeriod: string | null = comparison?.first_difference ?? null;
  let derivedFirstFields: string[] = [];

  const rows: PeriodCompareRow[] = sortedPeriods.map((period) => {
    const basePoint = baselineRun ? periodMaps.get(baselineRun.id)?.get(period) : undefined;
    const baselineTarget =
      typeof basePoint?.target === 'number' && Number.isFinite(basePoint.target) ? basePoint.target : null;
    const baselineTriggered = typeof basePoint?.triggered === 'boolean' ? basePoint.triggered : null;

    const targetsByRunId: Record<string, number | null> = {};
    const deltasByRunId: Record<string, number | null> = {};
    const triggeredByRunId: Record<string, boolean | null> = {};
    const fieldSet = new Set<string>(impactByPeriod.get(period)?.fields || []);
    let actionChanged = Boolean(impactByPeriod.get(period)?.actionChanged);

    for (const run of orderedRuns) {
      const point = periodMaps.get(run.id)?.get(period);
      const target = typeof point?.target === 'number' && Number.isFinite(point.target) ? point.target : null;
      const triggered = typeof point?.triggered === 'boolean' ? point.triggered : null;
      targetsByRunId[run.id] = target;
      triggeredByRunId[run.id] = triggered;
      deltasByRunId[run.id] =
        baselineTarget !== null && target !== null
          ? Math.round((target - baselineTarget) * 1e6) / 1e6
          : null;

      if (baselineRun && run.id !== baselineRun.id && !comparison?.impact?.length) {
        if (!basePoint || !point) {
          fieldSet.add('period');
          actionChanged = true;
        } else {
          if (basePoint.target !== point.target) {
            fieldSet.add('target');
            actionChanged = true;
          }
          if (basePoint.triggered !== point.triggered) {
            fieldSet.add('triggered');
            actionChanged = true;
          }
          if (
            typeof basePoint.percentile === 'number' &&
            typeof point.percentile === 'number' &&
            Math.abs(basePoint.percentile - point.percentile) > 1e-6
          ) {
            fieldSet.add('percentile');
          }
          if (
            typeof basePoint.pb === 'number' &&
            typeof point.pb === 'number' &&
            Math.abs(basePoint.pb - point.pb) > 1e-6
          ) {
            fieldSet.add('pb');
          }
        }
      }
    }

    const diffFields = Array.from(fieldSet);
    if (!derivedFirstPeriod && diffFields.length > 0) {
      derivedFirstPeriod = period;
      derivedFirstFields = diffFields;
    } else if (derivedFirstPeriod === period && !derivedFirstFields.length) {
      derivedFirstFields = diffFields;
    }

    return {
      period,
      baselineTarget,
      baselineTriggered,
      targetsByRunId,
      deltasByRunId,
      triggeredByRunId,
      diffFields,
      actionChanged,
      isFirstDivergence: false,
    };
  });

  for (const row of rows) {
    if (derivedFirstPeriod && row.period === derivedFirstPeriod) {
      row.isFirstDivergence = true;
    }
  }

  const firstDivergenceCause = comparison?.reason
    ? comparison.reason
        .split('、')
        .map((token) => DIFF_FIELD_LABELS[token] || token)
        .join('、')
    : derivedFirstFields.length
      ? translateDiffFields(derivedFirstFields)
      : '冻结容差内一致';

  return {
    orderedRuns,
    baselineRun,
    firstDivergencePeriod: derivedFirstPeriod,
    firstDivergenceCause,
    paramDiffsByRunId,
    rows,
    divergentCount: rows.filter((r) => r.diffFields.length > 0).length,
    actionChangedCount: rows.filter((r) => r.actionChanged).length,
  };
}

export function RsiReproductionCompare({
  runs,
  comparison,
  loading,
  error,
  onRetry,
  onTriggerCompare,
}: RsiReproductionCompareProps) {
  const [rowFilter, setRowFilter] = useState<'all' | 'divergent'>('all');

  const model = useMemo(
    () => computeVersionComparisonModel(runs, comparison),
    [runs, comparison],
  );

  if (loading && !runs.length) {
    return <StateView variant="loading" layout="table" title="正在加载策略版本对比…" />;
  }

  if (error) {
    return (
      <StateView
        variant="error"
        title="策略版本对比加载失败"
        action={onRetry ? <Button size="sm" onClick={onRetry}>重试</Button> : undefined}
      >
        {error}
      </StateView>
    );
  }

  if (!runs.length) {
    return (
      <StateView variant="empty" title="尚无策略复算记录">
        请先完成 H00922.CSI 原版、HSSCSOY 迁移版或创新版复算，即可生成三版本分歧对比。
      </StateView>
    );
  }

  const completedRuns = model.orderedRuns.filter((r) => r.status === 'complete');
  const displayRows =
    rowFilter === 'divergent' ? model.rows.filter((r) => r.diffFields.length > 0) : model.rows;

  const expectedSlots: Array<{ variant: 'original' | 'migration' | 'innovation'; fallbackTitle: string }> = [
    { variant: 'original', fallbackTitle: 'H00922.CSI 原版' },
    { variant: 'migration', fallbackTitle: 'HSSCSOY 迁移' },
    { variant: 'innovation', fallbackTitle: '创新版' },
  ];

  const candidateRuns = model.orderedRuns.filter((r) => r.id !== model.baselineRun?.id);

  return (
    <section
      className="rsi-m2-section"
      aria-label="M3 三版本策略复现对比"
      data-rsi-reproduction-compare=""
    >
      <div className="rsi-m2-header">
        <div className="rsi-m2-header-copy">
          <h3 className="rsi-m2-title">三版本复现与首次分歧对比</h3>
          <p className="rsi-m2-subtitle">
            对比 H00922.CSI 原版、HSSCSOY 迁移版与创新版的参数差异与逐期目标仓位
          </p>
        </div>
        {onTriggerCompare && completedRuns.length >= 2 ? (
          <Button
            size="sm"
            variant="secondary"
            data-rsi-trigger-compare=""
            onClick={() => onTriggerCompare(completedRuns.map((r) => r.id))}
          >
            重新生成正式对比记录
          </Button>
        ) : null}
      </div>

      {/* First Divergence Highlight Banner */}
      {completedRuns.length < 2 ? (
        <StatusBanner tone="info" title="待补充对比版本" data-rsi-divergence-banner="insufficient">
          当前已完成 {completedRuns.length} 个版本复算。至少需要 2 个已完成复算的版本以定位首次分歧期与原因。
        </StatusBanner>
      ) : model.firstDivergencePeriod ? (
        <StatusBanner tone="warning" title="首次分歧定位" data-rsi-divergence-banner="divergent">
          首次分歧期：<strong className="rsi-m2-num-inline">{model.firstDivergencePeriod}</strong> ·
          分歧原因：<strong>{model.firstDivergenceCause}</strong> ·
          累计分歧 {model.divergentCount} 期（其中仓位/动作变化 {model.actionChangedCount} 期）。
        </StatusBanner>
      ) : (
        <StatusBanner tone="success" title="冻结容差内一致" data-rsi-divergence-banner="aligned">
          各对比版本在全部 {model.rows.length} 期中目标仓位与触发状态一致，未发现分歧。
        </StatusBanner>
      )}

      {/* 3-Version Summary Columns (flat hairline, zero vertical dividers) */}
      <div className="rsi-compare-versions" data-rsi-compare-versions="">
        {expectedSlots.map((slot) => {
          const matched = model.orderedRuns.find((r) => r.variant === slot.variant);
          if (!matched) {
            return (
              <div key={slot.variant} className="rsi-compare-version-col" data-variant-slot={slot.variant}>
                <div className="rsi-compare-version-head">
                  <span className="rsi-compare-version-title">{slot.fallbackTitle}</span>
                  <Badge tone="neutral">未复算</Badge>
                </div>
                <span className="rsi-m2-subtitle">尚未运行该版本复算。</span>
              </div>
            );
          }

          const meta = variantDisplayMeta(matched);
          const diffs = model.paramDiffsByRunId[matched.id] || [];
          const periods = matched.periods || [];
          const triggeredCount = periods.filter((p) => p.triggered).length;
          const statusTone: Tone =
            matched.status === 'complete'
              ? 'success'
              : matched.status === 'partial'
                ? 'warning'
                : 'danger';

          return (
            <div key={matched.id} className="rsi-compare-version-col" data-variant-slot={slot.variant}>
              <div className="rsi-compare-version-head">
                <span className="rsi-compare-version-title">{meta.title}</span>
                <Badge tone={statusTone}>
                  {matched.status === 'complete' ? '已完成' : matched.status === 'partial' ? '部分完成' : '已阻塞'}
                </Badge>
              </div>
              <dl className="rsi-compare-param-list">
                <dt>标的</dt>
                <dd>{matched.parameters?.market || matched.input_market || '--'}</dd>
                <dt>滚动窗口</dt>
                <dd>{formatParamValue('window', matched.parameters?.window)}</dd>
                <dt>触发分位</dt>
                <dd>{formatParamValue('threshold', matched.parameters?.threshold)}</dd>
                <dt>触发期数</dt>
                <dd>
                  {periods.length ? `${triggeredCount} / ${periods.length} 期` : '--'}
                </dd>
              </dl>
              {diffs.length > 0 ? (
                <div className="rsi-compare-diff-badges" data-param-diffs={matched.id}>
                  {diffs.map((diff) => (
                    <Badge key={diff.key} tone="warning">
                      {diff.label}: {diff.before} → {diff.after}
                    </Badge>
                  ))}
                </div>
              ) : matched.id === model.baselineRun?.id ? (
                <Badge tone="neutral">基准版本</Badge>
              ) : (
                <Badge tone="success">参数与基准一致</Badge>
              )}
              {matched.sample_market_proxy ? (
                <span className="rsi-m2-subtitle">隔离样例迁移代理，不代表真实目标市场收益。</span>
              ) : null}
              {matched.status === 'blocked' && matched.gaps?.[0]?.blocked ? (
                <span
                  className="rsi-m2-subtitle rsi-m2-ellipsis"
                  data-tooltip={matched.gaps[0].blocked}
                >
                  阻塞：{matched.gaps[0].blocked}
                </span>
              ) : null}
            </div>
          );
        })}
      </div>

      {/* Period-by-Period Target Position Comparison Table */}
      <div className="rsi-compare-table-bar">
        <span className="rsi-m2-subtitle">
          逐期目标仓位对照（共 {model.rows.length} 期 · 分歧 {model.divergentCount} 期）
        </span>
        <SegmentedControl
          label="筛选逐期对比行"
          hideLegend
          size="sm"
          value={rowFilter}
          onChange={(next) => setRowFilter(next as 'all' | 'divergent')}
          options={[
            { value: 'all', label: '全部期次', badge: model.rows.length },
            { value: 'divergent', label: '仅看分歧期', badge: model.divergentCount },
          ]}
        />
      </div>

      {!displayRows.length ? (
        <StateView
          variant="empty"
          title={rowFilter === 'divergent' ? '无分歧期次' : '暂无逐期目标仓位数据'}
          action={
            rowFilter === 'divergent' ? (
              <Button size="sm" onClick={() => setRowFilter('all')}>
                查看全部期次
              </Button>
            ) : undefined
          }
        >
          {rowFilter === 'divergent'
            ? '当前对比版本在全部窗口内一致。'
            : '请确认复算状态为「已完成」且包含逐期输出。'}
        </StateView>
      ) : (
        <div className="market-table-scroll" tabIndex={0} role="region" aria-label="逐期目标仓位对比表">
          <table className="rsi-compare-table" data-rsi-compare-table="">
            <thead>
              <tr>
                <th scope="col">期间</th>
                {model.baselineRun ? (
                  <th scope="col" className="is-num">
                    {variantDisplayMeta(model.baselineRun).title} 仓位
                  </th>
                ) : null}
                {candidateRuns.map((run) => (
                  <th key={`${run.id}-target`} scope="col" className="is-num">
                    {variantDisplayMeta(run).title} 仓位
                  </th>
                ))}
                {candidateRuns.map((run) => (
                  <th key={`${run.id}-delta`} scope="col" className="is-num">
                    {variantDisplayMeta(run).title} 差值
                  </th>
                ))}
                <th scope="col">分歧字段</th>
              </tr>
            </thead>
            <tbody>
              {displayRows.map((row) => (
                <tr
                  key={row.period}
                  data-compare-period={row.period}
                  data-first-divergence={row.isFirstDivergence ? 'true' : undefined}
                  data-action-changed={row.actionChanged ? 'true' : undefined}
                >
                  <td className="rsi-m2-num-inline">
                    {row.period}
                    {row.isFirstDivergence ? (
                      <>
                        {' '}
                        <Badge tone="warning">首次分歧</Badge>
                      </>
                    ) : null}
                  </td>
                  {model.baselineRun ? (
                    <td className="is-num">{formatTargetPct(row.baselineTarget)}</td>
                  ) : null}
                  {candidateRuns.map((run) => (
                    <td key={`${row.period}-${run.id}-target`} className="is-num">
                      {formatTargetPct(row.targetsByRunId[run.id])}
                    </td>
                  ))}
                  {candidateRuns.map((run) => {
                    const delta = row.deltasByRunId[run.id];
                    const cls =
                      typeof delta === 'number' && delta > 0
                        ? 'is-num rsi-delta-pos'
                        : typeof delta === 'number' && delta < 0
                          ? 'is-num rsi-delta-neg'
                          : 'is-num';
                    return (
                      <td key={`${row.period}-${run.id}-delta`} className={cls}>
                        {formatSignedDeltaPct(delta)}
                      </td>
                    );
                  })}
                  <td>
                    <span
                      className="rsi-m2-ellipsis"
                      data-tooltip={translateDiffFields(row.diffFields)}
                    >
                      {translateDiffFields(row.diffFields)}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
