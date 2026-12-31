import { Badge } from '../../components';
import {
  REPRO_GF_DIM_ORDER,
  reproFormatKpiPct,
  reproFormatParamValue,
} from './reproFormatters';
import type {
  PeriodCompareRow,
  ReproductionKpis,
  ReproductionRun,
  StrategyTemplateDisplay,
  VersionComparisonModel,
} from './reproTypes';

export function ReproBaselineKpiItems({
  baselineKpis,
  baselineTitle,
  completedRunsCount,
  model,
}: {
  baselineKpis: ReproductionKpis;
  baselineTitle: string;
  completedRunsCount: number;
  model: VersionComparisonModel;
}) {
  return (
    <>
      <div className="rsi-repro-kpi-item">
        <span className="rsi-repro-kpi-label">平均目标仓位</span>
        <span className="rsi-repro-kpi-value">{reproFormatKpiPct(baselineKpis.avgWeightPct)}</span>
        <span className="rsi-repro-kpi-sub">
          复算 {baselineKpis.periodCount} 期 · 最低 {reproFormatKpiPct(baselineKpis.minWeightPct)}
        </span>
      </div>
      <div className="rsi-repro-kpi-item">
        <span className="rsi-repro-kpi-label">满仓期占比</span>
        <span className="rsi-repro-kpi-value">{reproFormatKpiPct(baselineKpis.fullInvestedPct)}</span>
        <span className="rsi-repro-kpi-sub">目标仓位 ≥ 99.9%</span>
      </div>
      <div className="rsi-repro-kpi-item">
        <span className="rsi-repro-kpi-label">触发减仓 / 空仓</span>
        <span className="rsi-repro-kpi-value">
          {baselineKpis.periodCount > 0 ? `${baselineKpis.triggeredCount} / ${baselineKpis.periodCount} 期` : '--'}
        </span>
        <span className="rsi-repro-kpi-sub rsi-m2-ellipsis" data-tooltip={`基准：${baselineTitle}`}>
          基准 {baselineTitle}
        </span>
      </div>
      <div className="rsi-repro-kpi-item">
        <span className="rsi-repro-kpi-label">
          {completedRunsCount < 2 ? '版本对照状态' : model.firstDivergencePeriod ? '首次分歧期' : '版本对照状态'}
        </span>
        <span
          className="rsi-repro-kpi-value"
          data-tone={completedRunsCount < 2 ? undefined : model.firstDivergencePeriod ? 'warning' : 'success'}
        >
          {completedRunsCount < 2 ? '单版本基线' : model.firstDivergencePeriod || '版本一致'}
        </span>
        <span
          className="rsi-repro-kpi-sub rsi-m2-ellipsis"
          data-tooltip={
            completedRunsCount < 2
              ? `已完成 ${completedRunsCount} 个版本 · 满 2 版自动定位分歧`
              : model.firstDivergencePeriod
                ? `${model.firstDivergenceCause} · 累计分歧 ${model.divergentCount} 期`
                : `全部 ${model.rows.length} 期容差内一致`
          }
        >
          {completedRunsCount < 2
            ? `已完成 ${completedRunsCount} 版 · 满 2 版自动比对`
            : model.firstDivergencePeriod
              ? `分歧 ${model.divergentCount} 期 · ${model.firstDivergenceCause}`
              : `全部 ${model.rows.length} 期容差内一致`}
        </span>
      </div>
    </>
  );
}

export function ReproVersionParamsBody({
  matched,
  strategy,
  effectiveParams,
  diffs,
  isBaseline,
}: {
  matched: ReproductionRun;
  strategy: StrategyTemplateDisplay;
  effectiveParams: Record<string, unknown>;
  diffs: Array<{ key: string; label: string; before: string; after: string }>;
  isBaseline: boolean;
}) {
  const periods = matched.periods || [];
  const triggeredCount = periods.filter((p) => p.triggered).length;
  return (
    <>
      <dl className="rsi-compare-param-list">
        <dt>标的</dt>
        <dd>{String(effectiveParams.market || matched.input_market || '--')}</dd>
        {strategy.id === 'composite_score_timing' ? (
          <>
            <dt>看多阈值</dt>
            <dd>{reproFormatParamValue('bullish_threshold', effectiveParams.bullish_threshold ?? 0.5)}</dd>
            <dt>看空阈值</dt>
            <dd>{reproFormatParamValue('bearish_threshold', effectiveParams.bearish_threshold ?? -0.5)}</dd>
            <dt>中性仓位</dt>
            <dd>{reproFormatParamValue('neutral_weight', effectiveParams.neutral_weight ?? 0.5)}</dd>
            <dt>覆盖期数</dt>
            <dd>{periods.length ? `${periods.length} 期` : '--'}</dd>
          </>
        ) : strategy.id === 'sector_rotation_top_k' ? (
          <>
            <dt>Top-K 行业数</dt>
            <dd>{reproFormatParamValue('top_k', effectiveParams.top_k ?? 5)}</dd>
            <dt>最低入选得分</dt>
            <dd>{reproFormatParamValue('min_score', effectiveParams.min_score)}</dd>
            {Array.isArray(effectiveParams.universe_fields) ? (
              <>
                <dt>行业候选池</dt>
                <dd>{reproFormatParamValue('universe_fields', effectiveParams.universe_fields)}</dd>
              </>
            ) : null}
            <dt>覆盖期数</dt>
            <dd>{periods.length ? `${periods.length} 期` : '--'}</dd>
          </>
        ) : strategy.id === 'gf_five_dim_dividend' ? (
          <>
            <dt>滚动窗口</dt>
            <dd>{reproFormatParamValue('window_months', effectiveParams.window_months ?? 60)}</dd>
            <dt>分位阈值</dt>
            <dd>{reproFormatParamValue('pct_threshold', effectiveParams.pct_threshold ?? 0.8)}</dd>
            <dt>MFI 超卖阈值</dt>
            <dd>{reproFormatParamValue('mfi_oversold', effectiveParams.mfi_oversold ?? 20)}</dd>
            <dt>启用维度</dt>
            <dd
              className="rsi-m2-ellipsis"
              data-tooltip={reproFormatParamValue('enabled_dimensions', effectiveParams.enabled_dimensions ?? REPRO_GF_DIM_ORDER)}
            >
              {reproFormatParamValue('enabled_dimensions', effectiveParams.enabled_dimensions ?? REPRO_GF_DIM_ORDER)}
            </dd>
            <dt>触发期数</dt>
            <dd>{periods.length ? `${triggeredCount} / ${periods.length} 期` : '--'}</dd>
          </>
        ) : (
          <>
            <dt>滚动窗口</dt>
            <dd>{reproFormatParamValue('window', effectiveParams.window)}</dd>
            <dt>触发分位</dt>
            <dd>{reproFormatParamValue('threshold', effectiveParams.threshold)}</dd>
            {effectiveParams.reduction !== undefined ? (
              <>
                <dt>减仓幅度</dt>
                <dd>{reproFormatParamValue('reduction', effectiveParams.reduction)}</dd>
              </>
            ) : null}
            <dt>触发期数</dt>
            <dd>{periods.length ? `${triggeredCount} / ${periods.length} 期` : '--'}</dd>
          </>
        )}
      </dl>
      {diffs.length > 0 ? (
        <div className="rsi-compare-diff-badges" data-param-diffs={matched.id}>
          {diffs.map((diff) => (
            <Badge key={diff.key} tone="warning">
              {diff.label}: {diff.before} → {diff.after}
            </Badge>
          ))}
        </div>
      ) : isBaseline ? (
        <Badge tone="neutral">基准版本</Badge>
      ) : (
        <Badge tone="success">参数与基准一致</Badge>
      )}
      {matched.sample_market_proxy ? (
        <span className="rsi-m2-subtitle">隔离样例迁移代理，不代表真实目标市场收益。</span>
      ) : null}
      {matched.status === 'blocked' && matched.gaps?.[0]?.blocked ? (
        <span className="rsi-m2-subtitle rsi-m2-ellipsis" data-tooltip={matched.gaps[0].blocked}>
          阻塞：{matched.gaps[0].blocked}
        </span>
      ) : null}
    </>
  );
}

export function ReproPeriodDeltaAndStatusCells({
  candidateRuns,
  deltasByRunId,
  period,
  isSingleRun,
  singleTarget,
  singleReduced,
  diffFieldsLabel,
  formatDelta,
}: {
  candidateRuns: ReproductionRun[];
  deltasByRunId: Record<string, number | null>;
  period: string;
  isSingleRun: boolean;
  singleTarget: number | null;
  singleReduced: boolean;
  diffFieldsLabel: string;
  formatDelta: (delta: number | null | undefined) => string;
}) {
  return (
    <>
      {candidateRuns.map((run) => {
        const delta = deltasByRunId[run.id];
        const cls =
          typeof delta === 'number' && delta > 0
            ? 'is-num rsi-delta-pos'
            : typeof delta === 'number' && delta < 0
              ? 'is-num rsi-delta-neg'
              : 'is-num';
        return (
          <td key={`${period}-${run.id}-delta`} className={cls}>
            {formatDelta(delta)}
          </td>
        );
      })}
      <td>
        {isSingleRun ? (
          singleTarget === null ? (
            <Badge tone="neutral">--</Badge>
          ) : singleReduced ? (
            <Badge tone="warning">触发减仓</Badge>
          ) : (
            <Badge tone="success">满仓持有</Badge>
          )
        ) : (
          <span className="rsi-m2-ellipsis" data-tooltip={diffFieldsLabel}>
            {diffFieldsLabel}
          </span>
        )}
      </td>
    </>
  );
}

export function ReproCompareTableHead({
  baselineTitle,
  candidateTitles,
  isSingleRun,
}: {
  baselineTitle: string | null;
  candidateTitles: Array<{ id: string; title: string }>;
  isSingleRun: boolean;
}) {
  return (
    <thead>
      <tr>
        <th scope="col">期间</th>
        {baselineTitle ? <th scope="col" className="is-num">{baselineTitle} 仓位</th> : null}
        {candidateTitles.map((c) => <th key={`${c.id}-target`} scope="col" className="is-num">{c.title} 仓位</th>)}
        {candidateTitles.map((c) => <th key={`${c.id}-delta`} scope="col" className="is-num">{c.title} 差值</th>)}
        <th scope="col">{isSingleRun ? '信号状态' : '分歧字段'}</th>
      </tr>
    </thead>
  );
}

export function computeSingleRunRowState(row: PeriodCompareRow, isSingleRun: boolean, baselineId?: string) {
  const singleTriggered = isSingleRun && baselineId ? row.triggeredByRunId[baselineId] : null;
  const singleTarget = isSingleRun && baselineId ? row.targetsByRunId[baselineId] : null;
  const singleReduced =
    singleTriggered === true ||
    (singleTriggered === null && typeof singleTarget === 'number' && singleTarget < 0.999);
  return { singleTarget, singleReduced };
}
