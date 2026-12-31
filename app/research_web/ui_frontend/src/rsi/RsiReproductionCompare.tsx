import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Badge, Button, SegmentedControl, StateView, StatusBanner, type Tone } from '../components';
import { FinGPTInteractiveChart } from '../FinGPTInteractiveChart';
import { ShellIcon } from '../icons';
import { request } from '../ResearchDrafts';
import type { ChartSeriesSpec, ChartViewSpec, InteractiveChartSpec } from '../fingpt-m2-types';
import {
  ReproAnnualReturnRows,
  ReproSensitivityInspectorCopy,
  ReproSensitivityMatrixRows,
} from './repro_parts/ReproPerformanceAnnualRows';
import {
  filterCompareDisplayRows,
  resolveSelectedSensitivityCell,
} from './repro_parts/reproFormatters';
import {
  ReproBaselineKpiItems,
  ReproCompareTableHead,
  ReproPeriodDeltaAndStatusCells,
  ReproVersionParamsBody,
  computeSingleRunRowState,
} from './repro_parts/ReproVersionCardsBody';
import type {
  CompareViewModel, DimensionWeightItem, FactorBreakdownItem, PeriodCompareRow,
  ReproductionCompareResult, ReproductionKpis, ReproductionPerformance, ReproductionPeriod,
  ReproductionRun, SectorWeightItem, SensitivityCellTone, SensitivityCellView, SensitivityFetcher,
  SensitivityGridCell, SensitivityGridModel, SensitivityGridRequest, SensitivityGridResponse,
  SensitivityGridRowView, SensitivityMetricKey, StrategyTemplateDisplay, VersionComparisonModel,
} from './repro_parts/reproTypes';
import '../styles/rsi-workbench-m2m4.css';

export type {
  CompareImpactRow, CompareParameterDifference, CompareVersionMeta, CompareViewModel,
  DimensionSignalDetail, DimensionWeightItem, FactorBreakdownItem, PeriodCompareRow,
  ReproductionAnnualReturn, ReproductionCompareResult, ReproductionKpis, ReproductionPerformance,
  ReproductionPeriod, ReproductionRun, ReproductionTheoryCurvePoint, SectorWeightItem,
  SensitivityCellTone, SensitivityCellView, SensitivityFetcher, SensitivityGridCell,
  SensitivityGridModel, SensitivityGridRequest, SensitivityGridResponse, SensitivityGridRowView,
  SensitivityMetricKey, StrategyTemplateDisplay, VersionComparisonModel,
} from './repro_parts/reproTypes';

export interface RsiReproductionCompareProps {
  runs: readonly ReproductionRun[]; comparison?: ReproductionCompareResult | null;
  loading?: boolean; error?: string; onRetry?: () => void; onTriggerCompare?: (runIds: string[]) => void;
  draftId?: string; sensitivityFetcher?: SensitivityFetcher;
  onApplySensitivityParams?: (params: { window: number; threshold: number }) => void;
}

const STRATEGY_TEMPLATE_LABELS: Record<string, string> = {
  pb_lf_60_inclusive_full: 'PB 分位择时',
  composite_score_timing: '多因子综合择时',
  sector_rotation_top_k: '行业轮动 Top-K',
  gf_five_dim_dividend: '广发五维度红利择时',
  technical_indicator_timing: '经典技术指标择时',
};

const GF_DIMENSION_LABELS: Record<string, string> = {
  macro: '宏观', valuation: '估值', crowding: '资金', volatility: '波动', price_volume: '价量',
};
const GF_DIMENSION_ORDER: readonly string[] = ['macro', 'valuation', 'crowding', 'volatility', 'price_volume'];

const PARAM_LABELS: Record<string, string> = {
  market: '标的', threshold: '触发分位', window: '滚动窗口', reduction: '减仓幅度',
  strategy_template: '策略模板', bullish_threshold: '看多阈值', bearish_threshold: '看空阈值',
  bullish_weight: '看多仓位', neutral_weight: '中性仓位', bearish_weight: '看空仓位',
  score_field: '得分字段', factor_weights: '因子权重', top_k: 'Top-K 行业数',
  min_score: '最低入选得分', universe_fields: '行业候选池', pct_threshold: '分位阈值',
  window_months: '滚动窗口', mfi_oversold: 'MFI 超卖阈值', enabled_dimensions: '启用维度',
  active_only_equal_weight: '仅活跃维度等权', indicator: '技术指标', signal_mode: '信号模式',
  lower_threshold: '下沿阈值', upper_threshold: '上沿阈值', hold_in_band: '区间沿用前仓',
};

const DIFF_FIELD_LABELS: Record<string, string> = {
  period: '覆盖期次', cutoff: '截止时点', window_start: '窗口起点', version: '数据版本',
  pb: 'PB 数值', rank: '分位排名', percentile: 'PB 分位', triggered: '触发状态',
  target: '目标仓位', target_weight: '目标仓位', composite_score: '综合得分', regime: '择时区间',
  factor_breakdown: '因子拆解', sector_weights: '行业权重', selected_sectors: '入选行业',
  sector_scores: '行业得分', dimension_weights: '五维度权重', dimension_signals: '五维度信号',
  active_dimensions: '活跃维度', indicator_value: '指标读数', effective: '生效时点',
};

const VARIANT_ORDER: Record<string, number> = { original: 0, migration: 1, innovation: 2 };

export function resolveEffectiveRunParams(run: ReproductionRun): Record<string, unknown> {
  return { ...(run.template_params || {}), ...(run.parameters || {}) };
}

export function resolveRunStrategyTemplate(
  run: ReproductionRun,
  comparison?: ReproductionCompareResult | null,
): StrategyTemplateDisplay {
  const params = resolveEffectiveRunParams(run);
  const versionIdx = comparison?.run_ids?.indexOf(run.id) ?? -1;
  const versionMeta = versionIdx >= 0 ? comparison?.versions?.[versionIdx] : undefined;
  let id =
    run.strategy_template ||
    run.rule ||
    (typeof params.strategy_template === 'string' ? params.strategy_template : '') ||
    (typeof params.strategy === 'string' ? params.strategy : '') ||
    versionMeta?.strategy_template ||
    comparison?.strategy_template ||
    '';

  if (!id) {
    const periods = run.periods || [];
    const hasGf =
      'pct_threshold' in params || 'window_months' in params || 'mfi_oversold' in params ||
      'enabled_dimensions' in params || 'active_only_equal_weight' in params ||
      periods.some((p) => (p.dimension_weights && Object.keys(p.dimension_weights).length > 0) ||
        (p.dimension_signals && Object.keys(p.dimension_signals).length > 0) ||
        (Array.isArray(p.active_dimensions) && p.active_dimensions.length > 0));
    const hasSector =
      'top_k' in params || 'universe_fields' in params || 'min_score' in params ||
      periods.some((p) => p.sector_weights && Object.keys(p.sector_weights).length > 0);
    const hasComp =
      'bullish_threshold' in params || 'bearish_threshold' in params || 'neutral_weight' in params ||
      'score_field' in params || 'factor_weights' in params ||
      periods.some((p) => (p.factor_breakdown && Object.keys(p.factor_breakdown).length > 0) || typeof p.composite_score === 'number');
    id = hasGf ? 'gf_five_dim_dividend' : hasSector ? 'sector_rotation_top_k' : hasComp ? 'composite_score_timing' : 'pb_lf_60_inclusive_full';
  }

  const label =
    (typeof run.strategy_label === 'string' && run.strategy_label.trim()) ||
    (typeof versionMeta?.strategy_label === 'string' && versionMeta.strategy_label.trim()) ||
    STRATEGY_TEMPLATE_LABELS[id] ||
    id;
  return { id, label };
}

export function resolvePeriodTarget(point?: ReproductionPeriod): number | null {
  if (!point) return null;
  if (typeof point.target === 'number' && Number.isFinite(point.target)) return point.target;
  if (typeof point.target_weight === 'number' && Number.isFinite(point.target_weight)) return point.target_weight;
  return null;
}

export function extractPeriodSectorWeights(point?: ReproductionPeriod): SectorWeightItem[] {
  const raw = point?.sector_weights;
  if (!raw || typeof raw !== 'object') return [];
  return Object.entries(raw)
    .filter((entry): entry is [string, number] => typeof entry[1] === 'number' && Number.isFinite(entry[1]))
    .map(([sector, weight]) => ({ sector, weight }))
    .sort((a, b) => (b.weight !== a.weight ? b.weight - a.weight : a.sector.localeCompare(b.sector)));
}

export function extractPeriodFactorBreakdown(point?: ReproductionPeriod): FactorBreakdownItem[] {
  const raw = point?.factor_breakdown;
  if (!raw || typeof raw !== 'object') return [];
  return Object.entries(raw)
    .map(([factor, value]) => ({ factor, value: typeof value === 'number' && Number.isFinite(value) ? value : null }))
    .sort((a, b) => a.factor.localeCompare(b.factor));
}

export function formatDimensionLabel(dim: string): string {
  return GF_DIMENSION_LABELS[dim] || dim;
}

export function formatDimensionDetail(detail: Record<string, unknown> | undefined): string {
  if (!detail || typeof detail !== 'object') return '';
  const parts: string[] = [];
  for (const [key, val] of Object.entries(detail)) {
    if (val === null || val === undefined || val === '') continue;
    if (typeof val === 'number' && Number.isFinite(val)) parts.push(`${key}=${Number.isInteger(val) ? String(val) : val.toFixed(2)}`);
    else if (typeof val === 'boolean') parts.push(`${key}=${val ? '是' : '否'}`);
    else if (typeof val === 'string') parts.push(`${key}=${val}`);
  }
  return parts.join(', ');
}

export function extractPeriodDimensionWeights(point?: ReproductionPeriod): DimensionWeightItem[] {
  const weights = point?.dimension_weights;
  const signals = point?.dimension_signals;
  const activeSet = Array.isArray(point?.active_dimensions) ? new Set(point.active_dimensions) : null;
  const keys = new Set<string>();
  if (weights && typeof weights === 'object') for (const key of Object.keys(weights)) keys.add(key);
  if (signals && typeof signals === 'object') {
    for (const [key, sig] of Object.entries(signals)) {
      if (sig && typeof sig.weight === 'number' && Number.isFinite(sig.weight)) keys.add(key);
    }
  }
  if (keys.size === 0) return [];

  const sortedKeys = Array.from(keys).sort((a, b) => {
    const idxA = GF_DIMENSION_ORDER.indexOf(a);
    const idxB = GF_DIMENSION_ORDER.indexOf(b);
    if (idxA >= 0 && idxB >= 0) return idxA - idxB;
    if (idxA >= 0) return -1;
    if (idxB >= 0) return 1;
    return a.localeCompare(b);
  });

  const items: DimensionWeightItem[] = [];
  for (const dim of sortedKeys) {
    const rawWeight = weights?.[dim];
    const sig = signals?.[dim];
    const weight = typeof rawWeight === 'number' && Number.isFinite(rawWeight) ? rawWeight : typeof sig?.weight === 'number' && Number.isFinite(sig.weight) ? sig.weight : null;
    if (weight === null) continue;
    const label = formatDimensionLabel(dim);
    const triggered = typeof sig?.triggered === 'boolean' ? sig.triggered : null;
    const active = activeSet ? activeSet.has(dim) : true;
    const statusText = triggered === true ? '触发减仓/现金' : triggered === false ? '未触发（持仓）' : '状态未明';
    const detailText = formatDimensionDetail(sig?.detail);
    items.push({ dimension: dim, label, weight, triggered, active, tooltip: `${label}（${dim}）· 权重 ${formatTargetPct(weight)} · ${statusText}${!active ? ' · 非活跃' : ''}${detailText ? ` · ${detailText}` : ''}` });
  }
  return items;
}

export function formatFactorScore(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  if (Math.abs(value) < 1e-9) return '0.00';
  return `${value > 0 ? '+' : ''}${value.toFixed(2)}`;
}

function stableRecordEqual(left?: Record<string, unknown>, right?: Record<string, unknown>): boolean {
  const lk = left ? Object.keys(left).sort() : [];
  const rk = right ? Object.keys(right).sort() : [];
  if (lk.length !== rk.length) return false;
  for (let i = 0; i < lk.length; i += 1) {
    const k = lk[i];
    if (k !== rk[i]) return false;
    const lv = left?.[k];
    const rv = right?.[k];
    if (typeof lv === 'number' && typeof rv === 'number') {
      if (Math.abs(lv - rv) > 1e-6) return false;
    } else if (lv !== rv) return false;
  }
  return true;
}

export function variantDisplayMeta(
  run: Pick<ReproductionRun, 'variant' | 'input_market' | 'target_market' | 'parameters'>,
): { key: string; title: string; badgeTone: Tone } {
  if (run.variant === 'original') return { key: 'original', title: `${run.parameters?.market || run.input_market || 'H00922.CSI'} 原版`, badgeTone: 'neutral' };
  if (run.variant === 'migration') return { key: 'migration', title: `${run.target_market || run.parameters?.market || run.input_market || 'HSSCSOY'} 迁移`, badgeTone: 'info' };
  if (run.variant === 'innovation') return { key: 'innovation', title: '创新版', badgeTone: 'warning' };
  return { key: run.variant || 'custom', title: run.variant || '未知版本', badgeTone: 'neutral' };
}

export function formatTargetPct(value: number | null | undefined): string { return typeof value === 'number' && Number.isFinite(value) ? `${(value * 100).toFixed(1)}%` : '--'; }
export function formatSignedDeltaPct(delta: number | null | undefined): string { if (typeof delta !== 'number' || !Number.isFinite(delta)) return '--'; const pct = delta * 100; return Math.abs(pct) < 1e-9 ? '0.0%' : `${pct > 0 ? '+' : ''}${pct.toFixed(1)}%`; }
export function formatKpiPct(value: number | null | undefined): string { return typeof value === 'number' && Number.isFinite(value) ? `${value.toFixed(1)}%` : '--'; }
export function formatSignedReturnPct(value: number | null | undefined): string { if (typeof value !== 'number' || !Number.isFinite(value)) return '--'; const pct = value * 100; return Math.abs(pct) < 1e-9 ? '0.00%' : `${pct > 0 ? '+' : ''}${pct.toFixed(2)}%`; }
export function formatDrawdownReductionPct(value: number | null | undefined): string { if (typeof value !== 'number' || !Number.isFinite(value)) return '--'; const pct = value * 100; return Math.abs(pct) < 1e-9 ? '0.0%' : `${pct > 0 ? '+' : ''}${pct.toFixed(1)}%`; }
export function formatPerformanceRatio(value: number | null | undefined): string { return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(2) : '--'; }
export function signedReturnToneClass(value: number | null | undefined): string { return typeof value !== 'number' || !Number.isFinite(value) ? '' : value > 1e-9 ? 'rsi-delta-pos' : value < -1e-9 ? 'rsi-delta-neg' : ''; }
export function hasValidPerformance(perf: ReproductionPerformance | null | undefined): perf is ReproductionPerformance { return Boolean(perf && typeof perf.return_periods === 'number' && Number.isFinite(perf.return_periods) && perf.return_periods >= 2 && Array.isArray(perf.theory_curve) && perf.theory_curve.length >= 2); }

export function formatParamValue(key: string, value: unknown): string {
  if (value === null || value === undefined || value === '') return '--';
  if (key === 'strategy_template') return STRATEGY_TEMPLATE_LABELS[String(value)] || String(value);
  if (['threshold', 'pct_threshold', 'reduction', 'bullish_weight', 'neutral_weight', 'bearish_weight'].includes(key)) {
    return typeof value === 'number' && Number.isFinite(value) ? `${(value * 100).toFixed(0)}%` : String(value);
  }
  if (key === 'window' || key === 'window_months') return typeof value === 'number' && Number.isFinite(value) ? `${value} 月` : String(value);
  if (key === 'mfi_oversold') return typeof value === 'number' && Number.isFinite(value) ? (Number.isInteger(value) ? String(value) : value.toFixed(1)) : String(value);
  if (key === 'enabled_dimensions' && Array.isArray(value)) return value.length ? value.map((d) => formatDimensionLabel(String(d))).join('、') : '--';
  if (key === 'active_only_equal_weight' && typeof value === 'boolean') return value ? '是' : '否';
  if (key === 'top_k') return typeof value === 'number' && Number.isFinite(value) ? `Top ${value}` : String(value);
  if (key === 'bullish_threshold' || key === 'bearish_threshold' || key === 'min_score') {
    return typeof value === 'number' && Number.isFinite(value) ? formatFactorScore(value) : String(value);
  }
  if (key === 'universe_fields' && Array.isArray(value)) return `${value.length} 个行业`;
  if (key === 'factor_weights' && typeof value === 'object') return `${Object.keys(value as Record<string, unknown>).length} 因子`;
  return String(value);
}

export function translateDiffFields(fields: readonly string[]): string {
  return fields.length ? fields.map((f) => DIFF_FIELD_LABELS[f] || f).join('、') : '--';
}

export function computeVersionComparisonModel(
  runs: readonly ReproductionRun[],
  comparison?: ReproductionCompareResult | null,
): VersionComparisonModel {
  const orderedRuns = [...runs].sort((a, b) => {
    const oa = VARIANT_ORDER[a.variant] ?? 99;
    const ob = VARIANT_ORDER[b.variant] ?? 99;
    return oa !== ob ? oa - ob : a.id.localeCompare(b.id);
  });
  const baselineId = comparison?.run_ids?.[0];
  const baselineRun =
    (baselineId ? orderedRuns.find((r) => r.id === baselineId) : null) ||
    orderedRuns.find((r) => r.variant === 'original') ||
    orderedRuns[0] ||
    null;

  const strategyByRunId: Record<string, StrategyTemplateDisplay> = {};
  for (const run of orderedRuns) strategyByRunId[run.id] = resolveRunStrategyTemplate(run, comparison);

  const paramDiffsByRunId: VersionComparisonModel['paramDiffsByRunId'] = {};
  if (comparison?.parameter_differences?.length) {
    for (const diff of comparison.parameter_differences) {
      paramDiffsByRunId[diff.run_id] = Object.entries(diff.changes || {}).map(([key, [before, after]]) => ({
        key, label: PARAM_LABELS[key] || key, before: formatParamValue(key, before), after: formatParamValue(key, after),
      }));
    }
  } else if (baselineRun) {
    const baseParams = resolveEffectiveRunParams(baselineRun);
    for (const run of orderedRuns) {
      if (run.id === baselineRun.id) continue;
      const runParams = resolveEffectiveRunParams(run);
      const changes: Array<{ key: string; label: string; before: string; after: string }> = [];
      for (const key of new Set([...Object.keys(baseParams), ...Object.keys(runParams)])) {
        const bv = baseParams[key];
        const av = runParams[key];
        const changed = typeof bv === 'object' && bv !== null && typeof av === 'object' && av !== null ? JSON.stringify(bv) !== JSON.stringify(av) : bv !== av;
        if (changed) changes.push({ key, label: PARAM_LABELS[key] || key, before: formatParamValue(key, bv), after: formatParamValue(key, av) });
      }
      paramDiffsByRunId[run.id] = changes;
    }
  }

  const periodMaps = new Map<string, Map<string, ReproductionPeriod>>();
  const allPeriods = new Set<string>();
  for (const run of orderedRuns) {
    const map = new Map<string, ReproductionPeriod>();
    for (const p of run.periods || []) { map.set(p.period, p); allPeriods.add(p.period); }
    periodMaps.set(run.id, map);
  }
  const impactByPeriod = new Map<string, { fields: Set<string>; actionChanged: boolean }>();
  for (const imp of comparison?.impact || []) {
    const ex = impactByPeriod.get(imp.period) || { fields: new Set<string>(), actionChanged: false };
    for (const f of imp.fields || []) ex.fields.add(f);
    if (imp.action_changed) ex.actionChanged = true;
    impactByPeriod.set(imp.period, ex);
    allPeriods.add(imp.period);
  }

  let derivedFirstPeriod: string | null = comparison?.first_difference ?? null;
  let derivedFirstFields: string[] = [];
  let hasRichBreakdown = false;

  const rows: PeriodCompareRow[] = Array.from(allPeriods).sort().map((period) => {
    const basePoint = baselineRun ? periodMaps.get(baselineRun.id)?.get(period) : undefined;
    const baselineTarget = resolvePeriodTarget(basePoint);
    const baselineTriggered = typeof basePoint?.triggered === 'boolean' ? basePoint.triggered : null;
    const targetsByRunId: Record<string, number | null> = {};
    const deltasByRunId: Record<string, number | null> = {};
    const triggeredByRunId: Record<string, boolean | null> = {};
    const sectorWeightsByRunId: Record<string, SectorWeightItem[]> = {};
    const factorBreakdownByRunId: Record<string, FactorBreakdownItem[]> = {};
    const dimensionWeightsByRunId: Record<string, DimensionWeightItem[]> = {};
    const compositeScoreByRunId: Record<string, number | null> = {};
    const fieldSet = new Set<string>(impactByPeriod.get(period)?.fields || []);
    let actionChanged = Boolean(impactByPeriod.get(period)?.actionChanged);

    for (const run of orderedRuns) {
      const point = periodMaps.get(run.id)?.get(period);
      const target = resolvePeriodTarget(point);
      const sw = extractPeriodSectorWeights(point);
      const fb = extractPeriodFactorBreakdown(point);
      const dw = extractPeriodDimensionWeights(point);
      if (sw.length > 0 || fb.length > 0 || dw.length > 0) hasRichBreakdown = true;
      targetsByRunId[run.id] = target;
      triggeredByRunId[run.id] = typeof point?.triggered === 'boolean' ? point.triggered : null;
      sectorWeightsByRunId[run.id] = sw;
      factorBreakdownByRunId[run.id] = fb;
      dimensionWeightsByRunId[run.id] = dw;
      compositeScoreByRunId[run.id] = typeof point?.composite_score === 'number' && Number.isFinite(point.composite_score) ? point.composite_score : null;
      deltasByRunId[run.id] = baselineTarget !== null && target !== null ? Math.round((target - baselineTarget) * 1e6) / 1e6 : null;
      if (baselineRun && run.id !== baselineRun.id && !comparison?.impact?.length) {
        if (!basePoint || !point) { fieldSet.add('period'); actionChanged = true; }
        else {
          if (baselineTarget !== target) { fieldSet.add('target'); actionChanged = true; }
          if (basePoint.triggered !== point.triggered) { fieldSet.add('triggered'); actionChanged = true; }
          if (!stableRecordEqual(basePoint.sector_weights, point.sector_weights)) { fieldSet.add('sector_weights'); actionChanged = true; }
          if (!stableRecordEqual(basePoint.dimension_weights, point.dimension_weights)) { fieldSet.add('dimension_weights'); actionChanged = true; }
          if (JSON.stringify(basePoint.dimension_signals || null) !== JSON.stringify(point.dimension_signals || null)) fieldSet.add('dimension_signals');
          if (JSON.stringify(basePoint.active_dimensions || null) !== JSON.stringify(point.active_dimensions || null)) fieldSet.add('active_dimensions');
          if (!stableRecordEqual(basePoint.factor_breakdown, point.factor_breakdown)) fieldSet.add('factor_breakdown');
          if (typeof basePoint.composite_score === 'number' && typeof point.composite_score === 'number' && Math.abs(basePoint.composite_score - point.composite_score) > 1e-6) fieldSet.add('composite_score');
          if (typeof basePoint.percentile === 'number' && typeof point.percentile === 'number' && Math.abs(basePoint.percentile - point.percentile) > 1e-6) fieldSet.add('percentile');
          if (typeof basePoint.pb === 'number' && typeof point.pb === 'number' && Math.abs(basePoint.pb - point.pb) > 1e-6) fieldSet.add('pb');
        }
      }
    }

    const diffFields = Array.from(fieldSet);
    if (!derivedFirstPeriod && diffFields.length > 0) { derivedFirstPeriod = period; derivedFirstFields = diffFields; }
    else if (derivedFirstPeriod === period && !derivedFirstFields.length) derivedFirstFields = diffFields;

    return {
      period, baselineTarget, baselineTriggered, targetsByRunId, deltasByRunId, triggeredByRunId,
      sectorWeightsByRunId, factorBreakdownByRunId, dimensionWeightsByRunId, compositeScoreByRunId,
      diffFields, actionChanged, isFirstDivergence: false,
    };
  });

  for (const row of rows) if (derivedFirstPeriod && row.period === derivedFirstPeriod) row.isFirstDivergence = true;
  const firstDivergenceCause = comparison?.reason
    ? comparison.reason.split('、').map((token) => DIFF_FIELD_LABELS[token] || token).join('、')
    : derivedFirstFields.length ? translateDiffFields(derivedFirstFields) : '冻结容差内一致';

  return {
    orderedRuns, baselineRun, strategyByRunId, firstDivergencePeriod: derivedFirstPeriod,
    firstDivergenceCause, paramDiffsByRunId, rows, hasRichBreakdown,
    divergentCount: rows.filter((r) => r.diffFields.length > 0).length,
    actionChangedCount: rows.filter((r) => r.actionChanged).length,
  };
}

export function computeReproductionKpis(run: ReproductionRun | undefined): ReproductionKpis {
  if (!run || !Array.isArray(run.periods) || run.periods.length === 0) {
    return { periodCount: 0, avgWeightPct: null, fullInvestedPct: null, triggeredCount: 0, minWeightPct: null };
  }
  const weights: number[] = [];
  let triggeredCount = 0;
  for (const point of run.periods) {
    const target = resolvePeriodTarget(point);
    if (target !== null) weights.push(target);
    if (typeof point.triggered === 'boolean') { if (point.triggered) triggeredCount += 1; }
    else if (target !== null && target < 0.999) triggeredCount += 1;
  }
  if (weights.length === 0) {
    return { periodCount: run.periods.length, avgWeightPct: null, fullInvestedPct: null, triggeredCount, minWeightPct: null };
  }
  const sum = weights.reduce((acc, w) => acc + w, 0);
  const fullCount = weights.filter((w) => w >= 0.999).length;
  return {
    periodCount: run.periods.length,
    avgWeightPct: Math.round((sum / weights.length) * 1000) / 10,
    fullInvestedPct: Math.round((fullCount / weights.length) * 1000) / 10,
    triggeredCount,
    minWeightPct: Math.round(Math.min(...weights) * 1000) / 10,
  };
}

export function buildReproductionSubtitle(model: VersionComparisonModel): string {
  const baseline = model.baselineRun || model.orderedRuns[0];
  if (!baseline) return '对比各复算版本的参数差异与逐期目标仓位';
  const strategyLabel = model.strategyByRunId[baseline.id]?.label || resolveRunStrategyTemplate(baseline).label;
  const effectiveParams = resolveEffectiveRunParams(baseline);
  const market = String(effectiveParams.market || baseline.input_market || baseline.target_market || '').trim();
  const periodCount = model.rows.length || (baseline.periods?.length ?? 0);
  if (model.orderedRuns.length === 1) {
    return [strategyLabel, market, periodCount > 0 ? `共 ${periodCount} 期逐月目标仓位` : '尚未产出逐月目标仓位'].filter(Boolean).join(' · ');
  }
  const titles = model.orderedRuns.map((run) => variantDisplayMeta(run).title);
  const joined = titles.length === 2 ? `${titles[0]}与${titles[1]}` : `${titles.slice(0, -1).join('、')}与${titles[titles.length - 1]}`;
  return `对比 ${joined} · ${strategyLabel} · 参数差异与逐期目标仓位`;
}

export function buildReproductionPositionChartSpec(model: CompareViewModel): InteractiveChartSpec | null {
  const completedRuns = model.orderedRuns.filter((r) => r.status === 'complete');
  if (!completedRuns.length || model.rows.length < 2) return null;
  const validRows = model.rows.filter((row) => completedRuns.some((run) => typeof row.targetsByRunId[run.id] === 'number' && Number.isFinite(row.targetsByRunId[run.id])));
  if (validRows.length < 2) return null;

  const periods = validRows.map((row) => row.period);
  const positionSeries: ChartSeriesSpec[] = [];
  for (const run of completedRuns) {
    let finiteCount = 0;
    let sumPct = 0;
    const data = validRows.map((row) => {
      const target = row.targetsByRunId[run.id];
      if (typeof target !== 'number' || !Number.isFinite(target)) return null;
      const pct = Math.round(target * 1000) / 10;
      finiteCount += 1;
      sumPct += pct;
      return pct;
    });
    if (finiteCount < 2) continue;
    positionSeries.push({ name: variantDisplayMeta(run).title, type: 'line', axis: 'left', unit: '%', badge: `均 ${(Math.round((sumPct / finiteCount) * 10) / 10).toFixed(1)}%`, data });
  }
  if (!positionSeries.length) return null;

  const primaryRun = (model.baselineRun && completedRuns.find((r) => r.id === model.baselineRun?.id)) || completedRuns[0];
  const primaryStrategy = model.strategyByRunId[primaryRun.id] || resolveRunStrategyTemplate(primaryRun);
  const referenceLines = [{ value: 50, label: '50% 中性仓位', axis: 'left' as const, style: 'dashed' as const }];
  const rangeText = `${periods[0]} 至 ${periods[periods.length - 1]}`;
  const footnote = model.firstDivergencePeriod
    ? `首次分歧期：${model.firstDivergencePeriod}（${model.firstDivergenceCause}） · 共 ${periods.length} 期（${rangeText}）`
    : completedRuns.length >= 2 ? `各完成版本在全部 ${periods.length} 期（${rangeText}）容差内一致` : `共 ${periods.length} 期逐月目标仓位（${rangeText}）`;
  const positionSubtitle = `${primaryStrategy.label} · 逐月目标仓位（0%–100%）`;
  const positionView: ChartViewSpec = {
    id: 'position', label: '目标仓位走势', type: 'line', subtitle: positionSubtitle, footnote,
    x_axis: { categories: periods }, y_axis: { label: '目标仓位', unit: '%' }, series: positionSeries, reference_lines: referenceLines,
  };

  const extraViews: ChartViewSpec[] = [];
  const isGfWithDims = (run: ReproductionRun) =>
    (model.strategyByRunId[run.id]?.id || resolveRunStrategyTemplate(run).id) === 'gf_five_dim_dividend' &&
    validRows.filter((row) => (row.dimensionWeightsByRunId[run.id] || []).length > 0).length >= 2;
  const gfRun = completedRuns.find((r) => r.id === primaryRun.id && isGfWithDims(r)) || completedRuns.find(isGfWithDims);

  if (gfRun) {
    const triggeredCounts: Array<number | null> = [];
    const activeCounts: Array<number | null> = [];
    let validDimPeriods = 0;
    for (const row of validRows) {
      const dims = row.dimensionWeightsByRunId[gfRun.id] || [];
      if (!dims.length) { triggeredCounts.push(null); activeCounts.push(null); continue; }
      validDimPeriods += 1;
      activeCounts.push(dims.filter((d) => d.active).length);
      triggeredCounts.push(dims.filter((d) => d.triggered === true || (d.triggered === null && d.active && d.weight <= 1e-6)).length);
    }
    if (validDimPeriods >= 2) {
      extraViews.push({
        id: 'dimensions', label: '五维度触发统计', type: 'bar',
        subtitle: `${variantDisplayMeta(gfRun).title} · 逐月活跃维度数与触发减仓维度数`,
        footnote: '每触发 1 个维度即按该维度等权切入现金；悬停可查看当期活跃与触发维度数',
        x_axis: { categories: periods }, y_axis: { label: '维度数', unit: '维' },
        series: [
          { name: '触发减仓维度数', type: 'bar', axis: 'left', unit: '维', data: triggeredCounts },
          { name: '活跃维度数', type: 'line', axis: 'left', unit: '维', style: 'dashed', data: activeCounts },
        ],
      });
    }
  }

  const perf = primaryRun.performance;
  if (hasValidPerformance(perf)) {
    extraViews.push({
      id: 'nav', label: '理论净值走势', type: 'line',
      subtitle: `${variantDisplayMeta(primaryRun).title} · 理论净值对照（基期 1.00，月末信号对应下月收益）`,
      footnote: `收益统计期：${perf.start_period} 至 ${perf.end_period}（共 ${perf.return_periods} 个月）· 现金按零无风险利率计 · 不含交易成本`,
      x_axis: { categories: perf.theory_curve.map((pt) => pt.period) }, y_axis: { label: '理论净值' },
      series: [
        { name: '策略理论净值', type: 'line', axis: 'left', badge: formatSignedReturnPct(perf.cumulative_return), data: perf.theory_curve.map((pt) => (typeof pt.strategy_nav === 'number' && Number.isFinite(pt.strategy_nav) ? Math.round(pt.strategy_nav * 10000) / 10000 : null)) },
        { name: '买入持有基准', type: 'line', axis: 'left', is_benchmark: true, style: 'dashed', badge: formatSignedReturnPct(perf.benchmark_cumulative_return), data: perf.theory_curve.map((pt) => (typeof pt.benchmark_nav === 'number' && Number.isFinite(pt.benchmark_nav) ? Math.round(pt.benchmark_nav * 10000) / 10000 : null)) },
      ],
      reference_lines: [{ value: 1, label: '1.00 基准起点', axis: 'left', style: 'dashed' }],
    });
  }

  const views = extraViews.length > 0 ? [positionView, ...extraViews] : undefined;
  return {
    version: 2, type: 'line', title: '策略仓位走势图', subtitle: positionSubtitle,
    x_axis: { categories: periods }, y_axis: { label: '目标仓位', unit: '%' },
    series: positionSeries, reference_lines: referenceLines, footnote,
    ...(views ? { views, default_view: 'position' } : {}),
  };
}

export const SENSITIVITY_METRICS: readonly { key: SensitivityMetricKey; label: string }[] = [
  { key: 'excess_cagr_pct', label: '年化超额' },
  { key: 'max_drawdown_pct', label: '最大回撤' },
  { key: 'sharpe_zero_rf', label: '夏普比率' },
  { key: 'cagr_pct', label: '年化 CAGR' },
];

export function formatSensitivityMetricValue(metric: SensitivityMetricKey, value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  if (metric === 'sharpe_zero_rf') return Math.abs(value) < 1e-9 ? '0.00' : value.toFixed(2);
  return Math.abs(value) < 1e-9 ? '0.00%' : `${value > 0 ? '+' : ''}${value.toFixed(2)}%`;
}

export function buildSensitivityGridModel(
  response: SensitivityGridResponse | null | undefined,
  metric: SensitivityMetricKey = 'excess_cagr_pct',
): SensitivityGridModel | null {
  if (!response || !Array.isArray(response.windows) || !Array.isArray(response.thresholds) || !response.windows.length || !response.thresholds.length) return null;
  const metricMeta = SENSITIVITY_METRICS.find((item) => item.key === metric) || SENSITIVITY_METRICS[0];
  const activeMetric = metricMeta.key;
  const cellMap = new Map<string, SensitivityGridCell>();
  for (const cell of response.cells || []) {
    if (cell && typeof cell.window === 'number' && typeof cell.threshold === 'number') cellMap.set(`${cell.window}:${cell.threshold}`, cell);
  }

  let maxPositiveAbs = 0;
  let maxNegativeAbs = 0;
  let bestCell: { window: number; threshold: number; value: number; formatted: string } | null = null;
  let eligibleCount = 0;
  for (const win of response.windows) {
    for (const th of response.thresholds) {
      const raw = cellMap.get(`${win}:${th}`) ?? null;
      if (!raw || !raw.eligible) continue;
      eligibleCount += 1;
      const val = raw[activeMetric];
      if (typeof val !== 'number' || !Number.isFinite(val)) continue;
      if (val > 1e-6) maxPositiveAbs = Math.max(maxPositiveAbs, Math.abs(val));
      else if (val < -1e-6) maxNegativeAbs = Math.max(maxNegativeAbs, Math.abs(val));
      if (!bestCell || val > bestCell.value) {
        bestCell = { window: win, threshold: th, value: val, formatted: formatSensitivityMetricValue(activeMetric, val) };
      }
    }
  }

  const baseline = response.baseline ?? null;
  const rows: SensitivityGridRowView[] = response.windows.map((win) => ({
    window: win,
    label: `${win} 月`,
    cells: response.thresholds.map((th): SensitivityCellView => {
      const raw = cellMap.get(`${win}:${th}`) ?? null;
      const eligible = Boolean(raw?.eligible);
      const rawVal = eligible && raw ? raw[activeMetric] : null;
      const value = typeof rawVal === 'number' && Number.isFinite(rawVal) ? rawVal : null;
      const formatted = formatSensitivityMetricValue(activeMetric, value);
      let tone: SensitivityCellTone = 'empty';
      let intensity: 1 | 2 | 3 = 1;
      if (eligible && value !== null) {
        if (Math.abs(value) <= 1e-6) tone = 'neutral';
        else {
          tone = value > 0 ? 'positive' : 'negative';
          const denom = value > 0 ? maxPositiveAbs : maxNegativeAbs;
          const r = denom > 0 ? Math.abs(value) / denom : 0;
          intensity = r <= 1 / 3 ? 1 : r <= 2 / 3 ? 2 : 3;
        }
      }
      const isBaseline = Boolean(baseline && baseline.window === win && Math.abs(baseline.threshold - th) < 1e-6);
      const isBest = Boolean(bestCell && bestCell.window === win && Math.abs(bestCell.threshold - th) < 1e-6);
      const tooltip = eligible && raw
        ? `${win} 月 × ${th}% 分位 · 年化超额 ${formatSensitivityMetricValue('excess_cagr_pct', raw.excess_cagr_pct)} · 年化 CAGR ${formatSensitivityMetricValue('cagr_pct', raw.cagr_pct)} · 最大回撤 ${formatSensitivityMetricValue('max_drawdown_pct', raw.max_drawdown_pct)} · 夏普 ${formatSensitivityMetricValue('sharpe_zero_rf', raw.sharpe_zero_rf)} · 均仓 ${formatKpiPct(raw.avg_weight_pct)}${isBaseline ? ' · 当前基线' : ''}${isBest ? ' · 网格最优' : ''}`
        : `${win} 月 × ${th}% 分位 · 不可评估${raw?.error ? `：${raw.error}` : ''}`;
      return { window: win, threshold: th, eligible, value, formatted, tone, intensity, isBaseline, isBest, tooltip, raw };
    }),
  }));

  return {
    metric: activeMetric, metricLabel: metricMeta.label, windows: [...response.windows], thresholds: [...response.thresholds],
    rows, bestCell, baselineCell: baseline ? { window: baseline.window, threshold: baseline.threshold } : null,
    eligibleCount, totalCount: response.windows.length * response.thresholds.length,
  };
}

export function RsiReproductionCompare({
  runs, comparison, loading, error, onRetry, onTriggerCompare, draftId, sensitivityFetcher, onApplySensitivityParams,
}: RsiReproductionCompareProps) {
  const [rowFilter, setRowFilter] = useState<'all' | 'divergent'>('all');
  const [sensMetric, setSensMetric] = useState<SensitivityMetricKey>('excess_cagr_pct');
  const [sensResult, setSensResult] = useState<SensitivityGridResponse | null>(null);
  const [sensLoading, setSensLoading] = useState(false);
  const [sensError, setSensError] = useState<string | null>(null);
  const [selectedCellKey, setSelectedCellKey] = useState<string | null>(null);
  const sensAbortRef = useRef<AbortController | null>(null);

  useEffect(() => () => { sensAbortRef.current?.abort(); }, []);

  const model = useMemo(() => computeVersionComparisonModel(runs, comparison), [runs, comparison]);
  const baselineKpis = useMemo(() => computeReproductionKpis(model.baselineRun ?? undefined), [model.baselineRun]);
  const positionChartSpec = useMemo(() => buildReproductionPositionChartSpec(model), [model]);
  const dynamicSubtitle = useMemo(() => buildReproductionSubtitle(model), [model]);
  const sensitivityModel = useMemo(() => buildSensitivityGridModel(sensResult, sensMetric), [sensResult, sensMetric]);

  const selectedSensitivityCell = useMemo(
    () => resolveSelectedSensitivityCell(sensitivityModel, selectedCellKey),
    [sensitivityModel, selectedCellKey],
  );

  const handleRunSensitivity = useCallback(async () => {
    const resolvedDraftId = draftId || '';
    if (!resolvedDraftId && !sensitivityFetcher) return;
    sensAbortRef.current?.abort();
    const controller = new AbortController();
    sensAbortRef.current = controller;
    setSensLoading(true);
    setSensError(null);
    const baseRun = model.baselineRun;
    const baseStrategy = baseRun ? model.strategyByRunId[baseRun.id]?.id || resolveRunStrategyTemplate(baseRun).id : undefined;
    const payload: SensitivityGridRequest = {
      variant: baseRun?.variant === 'migration' || baseRun?.variant === 'innovation' ? baseRun.variant : 'original',
      ...(baseStrategy ? { strategy_template: baseStrategy } : {}),
    };
    try {
      const response = sensitivityFetcher
        ? await sensitivityFetcher(resolvedDraftId, payload, controller.signal)
        : await request<SensitivityGridResponse>(`/${encodeURIComponent(resolvedDraftId)}/rsi/reproduction/sensitivity`, controller.signal, payload, 'POST');
      if (controller.signal.aborted) return;
      setSensResult(response);
      const best = response.best_excess_cell || response.best_sharpe_cell || response.best_drawdown_cell;
      if (best?.eligible) setSelectedCellKey(`${best.window}:${best.threshold}`);
      else if (response.baseline) setSelectedCellKey(`${response.baseline.window}:${response.baseline.threshold}`);
      else setSelectedCellKey(null);
    } catch (err) {
      if (!controller.signal.aborted) {
        setSensError(err instanceof Error && err.message ? err.message : '参数敏感性网格计算失败，请确认已完成 M2-B 月度数据核验');
      }
    } finally {
      if (!controller.signal.aborted) setSensLoading(false);
    }
  }, [draftId, sensitivityFetcher, model.baselineRun, model.strategyByRunId]);

  const isSingleRun = model.orderedRuns.length === 1;
  const displayRows = useMemo(
    () => filterCompareDisplayRows(model.rows, rowFilter, isSingleRun, model.baselineRun?.id),
    [model.rows, rowFilter, isSingleRun, model.baselineRun?.id],
  );

  if (loading && !runs.length) {
    return <StateView variant="loading" layout="table" title="正在加载策略版本对比…" />;
  }
  if (error) {
    return <StateView variant="error" title="策略版本对比加载失败" action={onRetry ? <Button size="sm" onClick={onRetry}>重试</Button> : undefined}>{error}</StateView>;
  }
  if (!runs.length) {
    return <StateView variant="empty" title="尚无策略复算记录">请先完成 H00922.CSI 原版、HSSCSOY 迁移版或创新版复算，即可生成三版本分歧对比。</StateView>;
  }

  const completedRuns = model.orderedRuns.filter((r) => r.status === 'complete');
  const candidateRuns = model.orderedRuns.filter((r) => r.id !== model.baselineRun?.id);
  const baselineTitle = model.baselineRun ? variantDisplayMeta(model.baselineRun).title : '基准版本';
  const baselinePerformance = hasValidPerformance(model.baselineRun?.performance) ? model.baselineRun.performance : null;
  const expectedSlots: Array<{ variant: 'original' | 'migration' | 'innovation'; fallbackTitle: string }> = [
    { variant: 'original', fallbackTitle: 'H00922.CSI 原版' },
    { variant: 'migration', fallbackTitle: 'HSSCSOY 迁移' },
    { variant: 'innovation', fallbackTitle: '创新版' },
  ];
  const paramDiffStripItems = candidateRuns.flatMap((run) => {
    const title = variantDisplayMeta(run).title;
    return (model.paramDiffsByRunId[run.id] || []).map((diff) => ({ runId: run.id, title, ...diff }));
  });
  const emptySlotCount = expectedSlots.filter((slot) => !model.orderedRuns.some((r) => r.variant === slot.variant)).length;
  const divergenceState = completedRuns.length < 2 ? 'insufficient' : model.firstDivergencePeriod ? 'divergent' : 'aligned';

  const renderPeriodTargetCell = (runId: string, row: PeriodCompareRow) => {
    const target = row.targetsByRunId[runId];
    const sectorWeights = row.sectorWeightsByRunId[runId] || [];
    const factorBreakdown = row.factorBreakdownByRunId[runId] || [];
    const dimensionWeights = row.dimensionWeightsByRunId[runId] || [];
    if (!sectorWeights.length && !factorBreakdown.length && !dimensionWeights.length) return formatTargetPct(target);
    const visibleSectors = sectorWeights.slice(0, 5);
    const extraSectors = sectorWeights.slice(5);
    const visibleFactors = factorBreakdown.slice(0, 4);
    const extraFactors = factorBreakdown.slice(4);
    return (
      <div className="rsi-compare-cell-stack">
        <span>{formatTargetPct(target)}</span>
        {dimensionWeights.length > 0 ? (
          <div className="rsi-period-badges" data-rsi-dimension-weights="">
            {dimensionWeights.map((item) => (
              <span key={item.dimension} className="rsi-period-chip rsi-dim-weight-chip" data-rsi-dim-chip={item.dimension} data-triggered={item.triggered === true ? 'true' : item.triggered === false ? 'false' : undefined} data-tooltip={item.tooltip}>
                <span className="rsi-period-chip-label">{item.label}</span><span className="rsi-period-chip-val">{formatTargetPct(item.weight)}</span>
              </span>
            ))}
          </div>
        ) : null}
        {visibleSectors.length > 0 ? (
          <div className="rsi-period-badges" data-rsi-sector-weights="">
            {visibleSectors.map((item) => {
              const weightText = formatTargetPct(item.weight);
              const tip = `${item.sector}：${weightText}`;
              return <span key={item.sector} className="rsi-period-chip" data-tooltip={tip}><span className="rsi-period-chip-label">{item.sector}</span><span className="rsi-period-chip-val">{weightText}</span></span>;
            })}
            {extraSectors.length > 0 ? <span className="rsi-period-chip" data-tooltip={extraSectors.map((s) => `${s.sector}: ${formatTargetPct(s.weight)}`).join(' · ')}><span className="rsi-period-chip-val">+{extraSectors.length}</span></span> : null}
          </div>
        ) : null}
        {visibleFactors.length > 0 ? (
          <div className="rsi-period-badges" data-rsi-factor-breakdown="">
            {visibleFactors.map((item) => {
              const scoreText = formatFactorScore(item.value);
              const sign = typeof item.value === 'number' && item.value > 0 ? 'pos' : typeof item.value === 'number' && item.value < 0 ? 'neg' : undefined;
              const tip = `${item.factor}：${scoreText}`;
              return <span key={item.factor} className="rsi-period-chip" data-tooltip={tip}><span className="rsi-period-chip-label">{item.factor}</span><span className="rsi-period-chip-val" data-sign={sign}>{scoreText}</span></span>;
            })}
            {extraFactors.length > 0 ? <span className="rsi-period-chip" data-tooltip={extraFactors.map((f) => `${f.factor}: ${formatFactorScore(f.value)}`).join(' · ')}><span className="rsi-period-chip-val">+{extraFactors.length}</span></span> : null}
          </div>
        ) : null}
      </div>
    );
  };

  return (
    <section className="rsi-m2-section" aria-label="M3 三版本策略复现对比" data-rsi-reproduction-compare="">
      <div className="rsi-repro-context-bar">
        <p className="rsi-m2-subtitle" data-rsi-repro-subtitle="" data-tooltip={dynamicSubtitle}>{dynamicSubtitle}</p>
        <div
          className="rsi-repro-status-pill"
          data-rsi-divergence-banner={divergenceState}
          data-tone={divergenceState === 'divergent' ? 'warning' : divergenceState === 'aligned' ? 'success' : 'info'}
          data-tooltip={
            divergenceState === 'divergent'
              ? `首次分歧 ${model.firstDivergencePeriod} · ${model.firstDivergenceCause} · 累计分歧 ${model.divergentCount} 期（仓位/动作变化 ${model.actionChangedCount} 期）`
              : divergenceState === 'aligned'
                ? `全部 ${model.rows.length} 期目标仓位与触发状态容差内一致`
                : `已完成 ${completedRuns.length} 个版本，满 2 版自动定位首次分歧`
          }
        >
          <Badge tone={divergenceState === 'divergent' ? 'warning' : divergenceState === 'aligned' ? 'success' : 'neutral'}>
            {divergenceState === 'divergent' ? `首次分歧 ${model.firstDivergencePeriod} · ${model.divergentCount} 期` : divergenceState === 'aligned' ? '冻结容差内一致' : `单版本基线 (${completedRuns.length})`}
          </Badge>
        </div>
      </div>

      <div className="rsi-repro-kpis" data-rsi-repro-kpis="">
        <ReproBaselineKpiItems baselineKpis={baselineKpis} baselineTitle={baselineTitle} completedRunsCount={completedRuns.length} model={model} />
      </div>

      {positionChartSpec ? (
        <div className="rsi-repro-chart-section" data-rsi-repro-chart="">
          <FinGPTInteractiveChart spec={positionChartSpec} compact wide />
        </div>
      ) : null}

      {baselinePerformance ? (
        <div className="rsi-repro-perf" data-rsi-repro-performance="">
          <div className="rsi-repro-perf-head">
            <h4 className="rsi-repro-perf-title">理论绩效与年度收益对照</h4>
            <span className="rsi-repro-perf-meta rsi-m2-num-inline" data-tooltip={`严格零前视：月末信号作用于下月指数收益（${baselinePerformance.start_period} 至 ${baselinePerformance.end_period}，共 ${baselinePerformance.return_periods} 个月）`}>
              {baselinePerformance.start_period} 至 {baselinePerformance.end_period} · {baselinePerformance.return_periods} 个月 · 年化波动 {formatKpiPct(baselinePerformance.annual_volatility * 100)} · 夏普 {formatPerformanceRatio(baselinePerformance.sharpe_zero_rf)}
            </span>
          </div>
          <div className="rsi-repro-kpis" data-rsi-repro-perf-kpis="">
            <div className="rsi-repro-kpi-item"><span className="rsi-repro-kpi-label">策略年化 CAGR</span><span className={`rsi-repro-kpi-value ${signedReturnToneClass(baselinePerformance.cagr)}`.trim()}>{formatSignedReturnPct(baselinePerformance.cagr)}</span><span className="rsi-repro-kpi-sub">买入持有 {formatSignedReturnPct(baselinePerformance.benchmark_cagr)}</span></div>
            <div className="rsi-repro-kpi-item"><span className="rsi-repro-kpi-label">最大回撤</span><span className={`rsi-repro-kpi-value ${signedReturnToneClass(baselinePerformance.max_drawdown)}`.trim()}>{formatSignedReturnPct(baselinePerformance.max_drawdown)}</span><span className="rsi-repro-kpi-sub">买入持有 {formatSignedReturnPct(baselinePerformance.benchmark_max_drawdown)}</span></div>
            <div className="rsi-repro-kpi-item"><span className="rsi-repro-kpi-label">回撤压缩幅度</span><span className={`rsi-repro-kpi-value ${signedReturnToneClass(baselinePerformance.drawdown_reduction_pct)}`.trim()}>{formatDrawdownReductionPct(baselinePerformance.drawdown_reduction_pct)}</span><span className="rsi-repro-kpi-sub">年化波动 {formatKpiPct(baselinePerformance.annual_volatility * 100)} vs 基准 {formatKpiPct(baselinePerformance.benchmark_annual_volatility * 100)}</span></div>
            <div className="rsi-repro-kpi-item"><span className="rsi-repro-kpi-label">相对买入持有超额</span><span className={`rsi-repro-kpi-value ${signedReturnToneClass(baselinePerformance.excess_cumulative_return)}`.trim()}>{formatSignedReturnPct(baselinePerformance.excess_cumulative_return)}</span><span className="rsi-repro-kpi-sub">累计 {formatSignedReturnPct(baselinePerformance.cumulative_return)} vs {formatSignedReturnPct(baselinePerformance.benchmark_cumulative_return)}</span></div>
          </div>
          {Array.isArray(baselinePerformance.annual_returns) && baselinePerformance.annual_returns.length > 0 ? (
            <div className="market-table-scroll rsi-repro-annual-scroll" tabIndex={0} role="region" aria-label="分年度收益对照表">
              <table className="rsi-compare-table rsi-repro-annual-table" data-rsi-repro-annual-table="">
                <thead>
                  <tr>
                    <th scope="col">年份</th>
                    <th scope="col" className="is-num">月数</th>
                    <th scope="col" className="is-num">策略收益</th>
                    <th scope="col" className="is-num">买入持有</th>
                    <th scope="col" className="is-num">超额收益</th>
                    <th scope="col" className="is-num">平均仓位</th>
                  </tr>
                </thead>
                <tbody><ReproAnnualReturnRows rows={baselinePerformance.annual_returns} /></tbody>
              </table>
            </div>
          ) : null}
        </div>
      ) : null}

      <div className="rsi-repro-sensitivity" data-rsi-param-sensitivity="">
        <div className="rsi-sens-head">
          <div className="rsi-sens-head-main">
            <h4 className="rsi-repro-perf-title">参数敏感性矩阵</h4>
            <div className="rsi-sens-metric-tabs" role="tablist" aria-label="参数敏感性指标切换" data-rsi-sensitivity-metrics="">
              {SENSITIVITY_METRICS.map((item) => (
                <button key={item.key} type="button" role="tab" className="rsi-sens-metric-tab" aria-selected={sensMetric === item.key} data-metric-tab={item.key} onClick={() => setSensMetric(item.key)}>
                  {item.label}
                </button>
              ))}
            </div>
          </div>
          <Button size="sm" variant="secondary" pending={sensLoading} disabled={(!draftId && !sensitivityFetcher) || sensLoading} data-rsi-sensitivity-run="" data-tooltip={draftId || sensitivityFetcher ? '基于已核验月度数据只读评估 2D 滚动窗口 × 分位阈值网格（严格零前视）' : '需关联研究项目草稿后运行敏感性网格'} onClick={() => { void handleRunSensitivity(); }}>
            运行敏感性网格
          </Button>
        </div>

        {sensError ? <StatusBanner tone="danger">{sensError}</StatusBanner> : null}

        {sensitivityModel ? (
          <>
            <div className="rsi-sens-meta" data-rsi-sensitivity-summary="">
              <span className="rsi-m2-subtitle">
                {STRATEGY_TEMPLATE_LABELS[sensResult?.strategy_template || ''] || sensResult?.strategy_template || '策略模板'}
                {sensResult?.market ? ` · ${sensResult.market}` : ''}
                {` · 可评估 ${sensitivityModel.eligibleCount} / ${sensitivityModel.totalCount} 格`}
              </span>
              <span className="rsi-sens-legend rsi-m2-subtitle">底划线为当前基线 · 框线为{sensitivityModel.metricLabel}最优</span>
            </div>
            <div className="market-table-scroll rsi-sens-scroll" tabIndex={0} role="region" aria-label="参数敏感性矩阵表">
              <table className="rsi-sens-matrix" data-rsi-sensitivity-table="">
                <thead>
                  <tr>
                    <th scope="col" className="rsi-sens-corner">滚动窗口 \ 分位阈值</th>
                    {sensitivityModel.thresholds.map((th) => <th key={th} scope="col" className="is-num">{th}%</th>)}
                  </tr>
                </thead>
                <tbody>
                  <ReproSensitivityMatrixRows sensitivityModel={sensitivityModel} selectedCell={selectedSensitivityCell} onSelectCell={setSelectedCellKey} />
                </tbody>
              </table>
            </div>
            <div className="rsi-sens-inspector" data-rsi-sensitivity-inspector="">
              <ReproSensitivityInspectorCopy selectedCell={selectedSensitivityCell} />
              <Button size="sm" variant="primary" data-rsi-sensitivity-apply="" disabled={!selectedSensitivityCell?.eligible || !onApplySensitivityParams} data-tooltip={selectedSensitivityCell?.eligible && onApplySensitivityParams ? `一键套用 ${selectedSensitivityCell.window} 月 × ${selectedSensitivityCell.threshold}% 分位至创新版复算参数` : '选择有效网格单元后即可一键套用参数'} onClick={() => { if (selectedSensitivityCell?.eligible && onApplySensitivityParams) onApplySensitivityParams({ window: selectedSensitivityCell.window, threshold: selectedSensitivityCell.threshold }); }}>
                套用此参数
              </Button>
            </div>
          </>
        ) : !sensLoading && !sensError ? (
          <p className="rsi-m2-subtitle" data-rsi-sensitivity-empty="">点击「运行敏感性网格」评估不同滚动窗口与分位阈值组合的严格零前视绩效表现。</p>
        ) : null}
      </div>

      <div className="rsi-compare-versions" data-rsi-compare-versions="" data-single-run={isSingleRun ? 'true' : undefined} data-unrun-count={String(emptySlotCount)}>
        {expectedSlots.map((slot) => {
          const matched = model.orderedRuns.find((r) => r.variant === slot.variant);
          if (!matched) {
            return (
              <div key={slot.variant} className="rsi-compare-version-col rsi-compare-version-col-empty" data-variant-slot={slot.variant} data-empty="true">
                <div className="rsi-compare-version-head">
                  <span className="rsi-compare-version-title">{slot.fallbackTitle}</span>
                  <Badge tone="neutral">未复算</Badge>
                </div>
                <span className="rsi-m2-subtitle">可选对照版本，按需运行后自动接入对比。</span>
              </div>
            );
          }
          const meta = variantDisplayMeta(matched);
          const strategy = model.strategyByRunId[matched.id] || resolveRunStrategyTemplate(matched, comparison);
          const statusTone: Tone = matched.status === 'complete' ? 'success' : matched.status === 'partial' ? 'warning' : 'danger';
          return (
            <div key={matched.id} className="rsi-compare-version-col" data-variant-slot={slot.variant}>
              <div className="rsi-compare-version-head">
                <span className="rsi-compare-version-title">{meta.title}</span>
                <div className="rsi-compare-version-badges">
                  <Badge tone="neutral" data-rsi-strategy-badge={strategy.id}>{strategy.label}</Badge>
                  <Badge tone={statusTone}>{matched.status === 'complete' ? '已完成' : matched.status === 'partial' ? '部分完成' : '已阻塞'}</Badge>
                </div>
              </div>
              <ReproVersionParamsBody matched={matched} strategy={strategy} effectiveParams={resolveEffectiveRunParams(matched)} diffs={model.paramDiffsByRunId[matched.id] || []} isBaseline={matched.id === model.baselineRun?.id} />
            </div>
          );
        })}
      </div>

      {paramDiffStripItems.length > 0 ? (
        <div className="rsi-compare-diff-strip" data-rsi-param-diff-strip="">
          <span className="rsi-compare-diff-strip-label">模板参数差异</span>
          <div className="rsi-compare-diff-badges">
            {paramDiffStripItems.map((item) => (
              <Badge key={`${item.runId}-${item.key}`} tone="warning">
                {item.title} · {item.label}: <span className="rsi-m2-num-inline">{item.before} → {item.after}</span>
              </Badge>
            ))}
          </div>
        </div>
      ) : null}

      <div className="rsi-compare-table-bar">
        <span className="rsi-m2-subtitle">
          {isSingleRun ? `逐期目标仓位明细（共 ${model.rows.length} 期 · 触发减仓 ${baselineKpis.triggeredCount} 期）` : `逐期目标仓位对照（共 ${model.rows.length} 期 · 分歧 ${model.divergentCount} 期）`}
        </span>
        <div className="rsi-compare-table-controls">
          {onTriggerCompare && completedRuns.length >= 2 ? (
            <Button size="sm" variant="ghost" data-rsi-trigger-compare="" onClick={() => onTriggerCompare(completedRuns.map((r) => r.id))}>
              <ShellIcon name="refresh" className="ui-icon" />重新生成正式对比记录
            </Button>
          ) : null}
          <SegmentedControl
            label="筛选逐期对比行"
            hideLegend
            size="sm"
            value={rowFilter}
            onChange={(next) => setRowFilter(next as 'all' | 'divergent')}
            options={isSingleRun ? [{ value: 'all', label: '全部期次', badge: model.rows.length }, { value: 'divergent', label: '仅看减仓期', badge: baselineKpis.triggeredCount }] : [{ value: 'all', label: '全部期次', badge: model.rows.length }, { value: 'divergent', label: '仅看分歧期', badge: model.divergentCount }]}
          />
        </div>
      </div>

      {!displayRows.length ? (
        <StateView variant="empty" title={rowFilter === 'divergent' ? (isSingleRun ? '无触发减仓期次' : '无分歧期次') : '暂无逐期目标仓位数据'} action={rowFilter === 'divergent' ? <Button size="sm" onClick={() => setRowFilter('all')}>查看全部期次</Button> : undefined}>
          {rowFilter === 'divergent' ? (isSingleRun ? '当前基准版本在全部窗口内均保持满仓持有。' : '当前对比版本在全部窗口内一致。') : '请确认复算状态为「已完成」且包含逐期输出。'}
        </StateView>
      ) : (
        <div className="market-table-scroll rsi-compare-table-scroll" tabIndex={0} role="region" aria-label="逐期目标仓位对比表">
          <table className="rsi-compare-table" data-rsi-compare-table="">
            <ReproCompareTableHead
              baselineTitle={model.baselineRun ? variantDisplayMeta(model.baselineRun).title : null}
              candidateTitles={candidateRuns.map((run) => ({ id: run.id, title: variantDisplayMeta(run).title }))}
              isSingleRun={isSingleRun}
            />
            <tbody>
              {displayRows.map((row) => {
                const { singleTarget, singleReduced } = computeSingleRunRowState(row, isSingleRun, model.baselineRun?.id);
                return (
                  <tr key={row.period} data-compare-period={row.period} data-first-divergence={row.isFirstDivergence ? 'true' : undefined} data-action-changed={row.actionChanged ? 'true' : undefined}>
                    <td className="rsi-m2-num-inline">{row.period}{row.isFirstDivergence ? <> <Badge tone="warning">首次分歧</Badge></> : null}</td>
                    {model.baselineRun ? <td className="is-num">{renderPeriodTargetCell(model.baselineRun.id, row)}</td> : null}
                    {candidateRuns.map((run) => <td key={`${row.period}-${run.id}-target`} className="is-num">{renderPeriodTargetCell(run.id, row)}</td>)}
                    <ReproPeriodDeltaAndStatusCells candidateRuns={candidateRuns} deltasByRunId={row.deltasByRunId} period={row.period} isSingleRun={isSingleRun} singleTarget={singleTarget} singleReduced={singleReduced} diffFieldsLabel={translateDiffFields(row.diffFields)} formatDelta={formatSignedDeltaPct} />
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
