import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Badge, Button, SegmentedControl, StateView, StatusBanner, type Tone } from '../components';
import { FinGPTInteractiveChart } from '../FinGPTInteractiveChart';
import { ShellIcon } from '../icons';
import { request } from '../ResearchDrafts';
import type { ChartSeriesSpec, ChartViewSpec, InteractiveChartSpec } from '../fingpt-m2-types';
import '../styles/rsi-workbench-m2m4.css';

export interface DimensionSignalDetail {
  triggered?: boolean;
  weight?: number;
  detail?: Record<string, unknown>;
}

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
  target_weight?: number | null;
  composite_score?: number | null;
  regime?: string;
  factor_breakdown?: Record<string, number | null>;
  sector_weights?: Record<string, number>;
  selected_sectors?: string[];
  sector_scores?: Record<string, number | null>;
  dimension_weights?: Record<string, number>;
  dimension_signals?: Record<string, DimensionSignalDetail>;
  active_dimensions?: string[];
  effective?: string;
}

export interface ReproductionAnnualReturn {
  year: string;
  months: number;
  strategy_return: number;
  benchmark_return: number;
  excess_return: number;
  avg_weight: number;
}

export interface ReproductionTheoryCurvePoint {
  period: string;
  strategy_nav: number;
  benchmark_nav: number;
  target_weight: number;
}

export interface ReproductionPerformance {
  return_periods: number;
  annualized_months?: number;
  start_period: string;
  end_period: string;
  cumulative_return: number;
  cagr: number | null;
  annual_volatility: number;
  max_drawdown: number;
  sharpe_zero_rf: number | null;
  benchmark_cumulative_return: number;
  benchmark_cagr: number | null;
  benchmark_annual_volatility: number;
  benchmark_max_drawdown: number;
  excess_cumulative_return: number;
  drawdown_reduction_pct: number | null;
  annual_returns: ReproductionAnnualReturn[];
  theory_curve: ReproductionTheoryCurvePoint[];
}

export interface ReproductionRun {
  id: string;
  variant: 'original' | 'migration' | 'innovation' | string;
  status: 'complete' | 'partial' | 'blocked' | string;
  rule?: string;
  strategy_template?: string;
  strategy_label?: string;
  template_params?: Record<string, unknown>;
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
    bullish_threshold?: number;
    bearish_threshold?: number;
    bullish_weight?: number;
    neutral_weight?: number;
    bearish_weight?: number;
    score_field?: string;
    factor_weights?: Record<string, number>;
    top_k?: number;
    min_score?: number;
    universe_fields?: string[];
    pct_threshold?: number;
    window_months?: number;
    mfi_oversold?: number;
    enabled_dimensions?: string[];
    active_only_equal_weight?: boolean;
    [key: string]: unknown;
  };
  tolerance?: { absolute?: number; relative?: number };
  periods?: ReproductionPeriod[];
  performance?: ReproductionPerformance | null;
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
  strategy_template?: string;
  strategy_label?: string;
  template_params?: Record<string, unknown>;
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
  strategy_template?: string;
  strategy_label?: string;
  template_params?: Record<string, unknown>;
  parameter_differences?: CompareParameterDifference[];
  impact?: CompareImpactRow[];
  versions?: CompareVersionMeta[];
  effectiveness?: string;
}

export type SensitivityMetricKey =
  | 'excess_cagr_pct'
  | 'max_drawdown_pct'
  | 'sharpe_zero_rf'
  | 'cagr_pct';

export interface SensitivityGridCell {
  window: number;
  threshold: number;
  eligible: boolean;
  return_periods: number;
  cagr_pct: number | null;
  excess_cagr_pct: number | null;
  cumulative_return_pct: number | null;
  benchmark_cagr_pct: number | null;
  max_drawdown_pct: number | null;
  drawdown_reduction_pct: number | null;
  sharpe_zero_rf: number | null;
  avg_weight_pct: number | null;
  error: string | null;
}

export interface SensitivityGridResponse {
  strategy_template: string;
  market: string | null;
  windows: number[];
  thresholds: number[];
  baseline: { window: number; threshold: number } | null;
  best_excess_cell: SensitivityGridCell | null;
  best_sharpe_cell: SensitivityGridCell | null;
  best_drawdown_cell: SensitivityGridCell | null;
  cells: SensitivityGridCell[];
}

export interface SensitivityGridRequest {
  windows?: number[];
  thresholds?: number[];
  variant?: string;
  strategy_template?: string;
  base_params?: Record<string, unknown>;
  start_month?: string;
  end_month?: string;
  market?: string;
}

export type SensitivityCellTone = 'positive' | 'negative' | 'neutral' | 'empty';

export interface SensitivityCellView {
  window: number;
  threshold: number;
  eligible: boolean;
  value: number | null;
  formatted: string;
  tone: SensitivityCellTone;
  intensity: 1 | 2 | 3;
  isBaseline: boolean;
  isBest: boolean;
  tooltip: string;
  raw: SensitivityGridCell | null;
}

export interface SensitivityGridRowView {
  window: number;
  label: string;
  cells: SensitivityCellView[];
}

export interface SensitivityGridModel {
  metric: SensitivityMetricKey;
  metricLabel: string;
  windows: number[];
  thresholds: number[];
  rows: SensitivityGridRowView[];
  bestCell: { window: number; threshold: number; value: number; formatted: string } | null;
  baselineCell: { window: number; threshold: number } | null;
  eligibleCount: number;
  totalCount: number;
}

export type SensitivityFetcher = (
  draftId: string,
  payload: SensitivityGridRequest,
  signal: AbortSignal,
) => Promise<SensitivityGridResponse>;

export interface RsiReproductionCompareProps {
  runs: readonly ReproductionRun[];
  comparison?: ReproductionCompareResult | null;
  loading?: boolean;
  error?: string;
  onRetry?: () => void;
  onTriggerCompare?: (runIds: string[]) => void;
  draftId?: string;
  sensitivityFetcher?: SensitivityFetcher;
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
  macro: '宏观',
  valuation: '估值',
  crowding: '资金',
  volatility: '波动',
  price_volume: '价量',
};

const GF_DIMENSION_ORDER: readonly string[] = [
  'macro',
  'valuation',
  'crowding',
  'volatility',
  'price_volume',
];

const PARAM_LABELS: Record<string, string> = {
  market: '标的',
  threshold: '触发分位',
  window: '滚动窗口',
  reduction: '减仓幅度',
  strategy_template: '策略模板',
  bullish_threshold: '看多阈值',
  bearish_threshold: '看空阈值',
  bullish_weight: '看多仓位',
  neutral_weight: '中性仓位',
  bearish_weight: '看空仓位',
  score_field: '得分字段',
  factor_weights: '因子权重',
  top_k: 'Top-K 行业数',
  min_score: '最低入选得分',
  universe_fields: '行业候选池',
  pct_threshold: '分位阈值',
  window_months: '滚动窗口',
  mfi_oversold: 'MFI 超卖阈值',
  enabled_dimensions: '启用维度',
  active_only_equal_weight: '仅活跃维度等权',
  indicator: '技术指标',
  signal_mode: '信号模式',
  lower_threshold: '下沿阈值',
  upper_threshold: '上沿阈值',
  hold_in_band: '区间沿用前仓',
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
  target_weight: '目标仓位',
  composite_score: '综合得分',
  regime: '择时区间',
  factor_breakdown: '因子拆解',
  sector_weights: '行业权重',
  selected_sectors: '入选行业',
  sector_scores: '行业得分',
  dimension_weights: '五维度权重',
  dimension_signals: '五维度信号',
  active_dimensions: '活跃维度',
  indicator_value: '指标读数',
  effective: '生效时点',
};

const VARIANT_ORDER: Record<string, number> = {
  original: 0,
  migration: 1,
  innovation: 2,
};

export interface StrategyTemplateDisplay {
  id: string;
  label: string;
}

export interface SectorWeightItem {
  sector: string;
  weight: number;
}

export interface FactorBreakdownItem {
  factor: string;
  value: number | null;
}

export interface DimensionWeightItem {
  dimension: string;
  label: string;
  weight: number;
  triggered: boolean | null;
  active: boolean;
  tooltip: string;
}

export function resolveEffectiveRunParams(run: ReproductionRun): Record<string, unknown> {
  return {
    ...(run.template_params || {}),
    ...(run.parameters || {}),
  };
}

export function resolveRunStrategyTemplate(
  run: ReproductionRun,
  comparison?: ReproductionCompareResult | null,
): StrategyTemplateDisplay {
  const params = resolveEffectiveRunParams(run);
  const versionIdx = comparison?.run_ids?.indexOf(run.id) ?? -1;
  const versionMeta = versionIdx >= 0 ? comparison?.versions?.[versionIdx] : undefined;

  const explicitId =
    run.strategy_template ||
    run.rule ||
    (typeof params.strategy_template === 'string' ? params.strategy_template : '') ||
    (typeof params.strategy === 'string' ? params.strategy : '') ||
    versionMeta?.strategy_template ||
    comparison?.strategy_template ||
    '';

  let id = explicitId;
  if (!id) {
    const periods = run.periods || [];
    const hasGfFiveDimSignal =
      'pct_threshold' in params ||
      'window_months' in params ||
      'mfi_oversold' in params ||
      'enabled_dimensions' in params ||
      'active_only_equal_weight' in params ||
      periods.some(
        (p) =>
          (p.dimension_weights && Object.keys(p.dimension_weights).length > 0) ||
          (p.dimension_signals && Object.keys(p.dimension_signals).length > 0) ||
          (Array.isArray(p.active_dimensions) && p.active_dimensions.length > 0),
      );
    const hasSectorSignal =
      'top_k' in params ||
      'universe_fields' in params ||
      'min_score' in params ||
      periods.some((p) => p.sector_weights && Object.keys(p.sector_weights).length > 0);
    const hasCompositeSignal =
      'bullish_threshold' in params ||
      'bearish_threshold' in params ||
      'neutral_weight' in params ||
      'score_field' in params ||
      'factor_weights' in params ||
      periods.some(
        (p) =>
          (p.factor_breakdown && Object.keys(p.factor_breakdown).length > 0) ||
          typeof p.composite_score === 'number',
      );
    id = hasGfFiveDimSignal
      ? 'gf_five_dim_dividend'
      : hasSectorSignal
        ? 'sector_rotation_top_k'
        : hasCompositeSignal
          ? 'composite_score_timing'
          : 'pb_lf_60_inclusive_full';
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
    .map(([factor, value]) => ({
      factor,
      value: typeof value === 'number' && Number.isFinite(value) ? value : null,
    }))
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
    if (typeof val === 'number' && Number.isFinite(val)) {
      const formatted = Number.isInteger(val) ? String(val) : val.toFixed(2);
      parts.push(`${key}=${formatted}`);
    } else if (typeof val === 'boolean') {
      parts.push(`${key}=${val ? '是' : '否'}`);
    } else if (typeof val === 'string') {
      parts.push(`${key}=${val}`);
    }
  }
  return parts.join(', ');
}

export function extractPeriodDimensionWeights(point?: ReproductionPeriod): DimensionWeightItem[] {
  const weights = point?.dimension_weights;
  const signals = point?.dimension_signals;
  const activeSet = Array.isArray(point?.active_dimensions) ? new Set(point.active_dimensions) : null;
  const keys = new Set<string>();
  if (weights && typeof weights === 'object') {
    for (const key of Object.keys(weights)) keys.add(key);
  }
  if (signals && typeof signals === 'object') {
    for (const [key, sig] of Object.entries(signals)) {
      if (sig && typeof sig.weight === 'number' && Number.isFinite(sig.weight)) {
        keys.add(key);
      }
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
    const weight =
      typeof rawWeight === 'number' && Number.isFinite(rawWeight)
        ? rawWeight
        : typeof sig?.weight === 'number' && Number.isFinite(sig.weight)
          ? sig.weight
          : null;
    if (weight === null) continue;
    const label = formatDimensionLabel(dim);
    const triggered = typeof sig?.triggered === 'boolean' ? sig.triggered : null;
    const active = activeSet ? activeSet.has(dim) : true;
    const statusText =
      triggered === true ? '触发减仓/现金' : triggered === false ? '未触发（持仓）' : '状态未明';
    const detailText = formatDimensionDetail(sig?.detail);
    const tooltip = `${label}（${dim}）· 权重 ${formatTargetPct(weight)} · ${statusText}${!active ? ' · 非活跃' : ''}${detailText ? ` · ${detailText}` : ''}`;
    items.push({ dimension: dim, label, weight, triggered, active, tooltip });
  }
  return items;
}

export function formatFactorScore(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  if (Math.abs(value) < 1e-9) return '0.00';
  return `${value > 0 ? '+' : ''}${value.toFixed(2)}`;
}

function stableRecordEqual(
  left: Record<string, unknown> | undefined,
  right: Record<string, unknown> | undefined,
): boolean {
  const leftKeys = left ? Object.keys(left).sort() : [];
  const rightKeys = right ? Object.keys(right).sort() : [];
  if (leftKeys.length !== rightKeys.length) return false;
  for (let i = 0; i < leftKeys.length; i += 1) {
    const key = leftKeys[i];
    if (key !== rightKeys[i]) return false;
    const lv = left?.[key];
    const rv = right?.[key];
    if (typeof lv === 'number' && typeof rv === 'number') {
      if (Math.abs(lv - rv) > 1e-6) return false;
    } else if (lv !== rv) {
      return false;
    }
  }
  return true;
}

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

export function formatParamValue(key: string, value: unknown): string {
  if (value === null || value === undefined || value === '') return '--';
  if (key === 'strategy_template') {
    const id = String(value);
    return STRATEGY_TEMPLATE_LABELS[id] || id;
  }
  if (
    key === 'threshold' ||
    key === 'pct_threshold' ||
    key === 'reduction' ||
    key === 'bullish_weight' ||
    key === 'neutral_weight' ||
    key === 'bearish_weight'
  ) {
    return typeof value === 'number' && Number.isFinite(value) ? `${(value * 100).toFixed(0)}%` : String(value);
  }
  if (key === 'window' || key === 'window_months') {
    return typeof value === 'number' && Number.isFinite(value) ? `${value} 月` : String(value);
  }
  if (key === 'mfi_oversold') {
    return typeof value === 'number' && Number.isFinite(value)
      ? Number.isInteger(value)
        ? String(value)
        : value.toFixed(1)
      : String(value);
  }
  if (key === 'enabled_dimensions' && Array.isArray(value)) {
    return value.length ? value.map((d) => formatDimensionLabel(String(d))).join('、') : '--';
  }
  if (key === 'active_only_equal_weight' && typeof value === 'boolean') {
    return value ? '是' : '否';
  }
  if (key === 'top_k') {
    return typeof value === 'number' && Number.isFinite(value) ? `Top ${value}` : String(value);
  }
  if (key === 'bullish_threshold' || key === 'bearish_threshold' || key === 'min_score') {
    return typeof value === 'number' && Number.isFinite(value) ? formatFactorScore(value) : String(value);
  }
  if (key === 'universe_fields' && Array.isArray(value)) {
    return `${value.length} 个行业`;
  }
  if (key === 'factor_weights' && typeof value === 'object') {
    return `${Object.keys(value as Record<string, unknown>).length} 因子`;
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
  sectorWeightsByRunId: Record<string, SectorWeightItem[]>;
  factorBreakdownByRunId: Record<string, FactorBreakdownItem[]>;
  dimensionWeightsByRunId: Record<string, DimensionWeightItem[]>;
  compositeScoreByRunId: Record<string, number | null>;
  diffFields: string[];
  actionChanged: boolean;
  isFirstDivergence: boolean;
}

export interface VersionComparisonModel {
  orderedRuns: ReproductionRun[];
  baselineRun: ReproductionRun | null;
  strategyByRunId: Record<string, StrategyTemplateDisplay>;
  firstDivergencePeriod: string | null;
  firstDivergenceCause: string;
  paramDiffsByRunId: Record<string, Array<{ key: string; label: string; before: string; after: string }>>;
  rows: PeriodCompareRow[];
  hasRichBreakdown: boolean;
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

  const strategyByRunId: Record<string, StrategyTemplateDisplay> = {};
  for (const run of orderedRuns) {
    strategyByRunId[run.id] = resolveRunStrategyTemplate(run, comparison);
  }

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
    const baseParams = resolveEffectiveRunParams(baselineRun);
    for (const run of orderedRuns) {
      if (run.id === baselineRun.id) continue;
      const runParams = resolveEffectiveRunParams(run);
      const keys = Array.from(new Set([...Object.keys(baseParams), ...Object.keys(runParams)]));
      const changes: Array<{ key: string; label: string; before: string; after: string }> = [];
      for (const key of keys) {
        const beforeVal = baseParams[key];
        const afterVal = runParams[key];
        const changed =
          typeof beforeVal === 'object' && beforeVal !== null && typeof afterVal === 'object' && afterVal !== null
            ? JSON.stringify(beforeVal) !== JSON.stringify(afterVal)
            : beforeVal !== afterVal;
        if (changed) {
          changes.push({
            key,
            label: PARAM_LABELS[key] || key,
            before: formatParamValue(key, beforeVal),
            after: formatParamValue(key, afterVal),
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

  let hasRichBreakdown = false;

  const rows: PeriodCompareRow[] = sortedPeriods.map((period) => {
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
      const triggered = typeof point?.triggered === 'boolean' ? point.triggered : null;
      const sectorWeights = extractPeriodSectorWeights(point);
      const factorBreakdown = extractPeriodFactorBreakdown(point);
      const dimensionWeights = extractPeriodDimensionWeights(point);
      if (sectorWeights.length > 0 || factorBreakdown.length > 0 || dimensionWeights.length > 0) {
        hasRichBreakdown = true;
      }
      targetsByRunId[run.id] = target;
      triggeredByRunId[run.id] = triggered;
      sectorWeightsByRunId[run.id] = sectorWeights;
      factorBreakdownByRunId[run.id] = factorBreakdown;
      dimensionWeightsByRunId[run.id] = dimensionWeights;
      compositeScoreByRunId[run.id] =
        typeof point?.composite_score === 'number' && Number.isFinite(point.composite_score)
          ? point.composite_score
          : null;
      deltasByRunId[run.id] =
        baselineTarget !== null && target !== null
          ? Math.round((target - baselineTarget) * 1e6) / 1e6
          : null;

      if (baselineRun && run.id !== baselineRun.id && !comparison?.impact?.length) {
        if (!basePoint || !point) {
          fieldSet.add('period');
          actionChanged = true;
        } else {
          if (baselineTarget !== target) {
            fieldSet.add('target');
            actionChanged = true;
          }
          if (basePoint.triggered !== point.triggered) {
            fieldSet.add('triggered');
            actionChanged = true;
          }
          if (!stableRecordEqual(basePoint.sector_weights, point.sector_weights)) {
            fieldSet.add('sector_weights');
            actionChanged = true;
          }
          if (!stableRecordEqual(basePoint.dimension_weights, point.dimension_weights)) {
            fieldSet.add('dimension_weights');
            actionChanged = true;
          }
          if (JSON.stringify(basePoint.dimension_signals || null) !== JSON.stringify(point.dimension_signals || null)) {
            fieldSet.add('dimension_signals');
          }
          if (JSON.stringify(basePoint.active_dimensions || null) !== JSON.stringify(point.active_dimensions || null)) {
            fieldSet.add('active_dimensions');
          }
          if (!stableRecordEqual(basePoint.factor_breakdown, point.factor_breakdown)) {
            fieldSet.add('factor_breakdown');
          }
          if (
            typeof basePoint.composite_score === 'number' &&
            typeof point.composite_score === 'number' &&
            Math.abs(basePoint.composite_score - point.composite_score) > 1e-6
          ) {
            fieldSet.add('composite_score');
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
      sectorWeightsByRunId,
      factorBreakdownByRunId,
      dimensionWeightsByRunId,
      compositeScoreByRunId,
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
    strategyByRunId,
    firstDivergencePeriod: derivedFirstPeriod,
    firstDivergenceCause,
    paramDiffsByRunId,
    rows,
    hasRichBreakdown,
    divergentCount: rows.filter((r) => r.diffFields.length > 0).length,
    actionChangedCount: rows.filter((r) => r.actionChanged).length,
  };
}

export type CompareViewModel = VersionComparisonModel;

export interface ReproductionKpis {
  periodCount: number;
  avgWeightPct: number | null;
  fullInvestedPct: number | null;
  triggeredCount: number;
  minWeightPct: number | null;
}

export function formatKpiPct(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  return `${value.toFixed(1)}%`;
}

export function formatSignedReturnPct(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  const pct = value * 100;
  if (Math.abs(pct) < 1e-9) return '0.00%';
  return `${pct > 0 ? '+' : ''}${pct.toFixed(2)}%`;
}

export function formatDrawdownReductionPct(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  const pct = value * 100;
  if (Math.abs(pct) < 1e-9) return '0.0%';
  return `${pct > 0 ? '+' : ''}${pct.toFixed(1)}%`;
}

export function formatPerformanceRatio(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  return value.toFixed(2);
}

export function signedReturnToneClass(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '';
  if (value > 1e-9) return 'rsi-delta-pos';
  if (value < -1e-9) return 'rsi-delta-neg';
  return '';
}

export function hasValidPerformance(
  perf: ReproductionPerformance | null | undefined,
): perf is ReproductionPerformance {
  return Boolean(
    perf &&
      typeof perf.return_periods === 'number' &&
      Number.isFinite(perf.return_periods) &&
      perf.return_periods >= 2 &&
      Array.isArray(perf.theory_curve) &&
      perf.theory_curve.length >= 2,
  );
}

export function computeReproductionKpis(run: ReproductionRun | undefined): ReproductionKpis {
  if (!run || !Array.isArray(run.periods) || run.periods.length === 0) {
    return {
      periodCount: 0,
      avgWeightPct: null,
      fullInvestedPct: null,
      triggeredCount: 0,
      minWeightPct: null,
    };
  }
  const periods = run.periods;
  const weights: number[] = [];
  let triggeredCount = 0;
  for (const point of periods) {
    const target = resolvePeriodTarget(point);
    if (target !== null) {
      weights.push(target);
    }
    if (typeof point.triggered === 'boolean') {
      if (point.triggered) triggeredCount += 1;
    } else if (target !== null && target < 0.999) {
      triggeredCount += 1;
    }
  }
  if (weights.length === 0) {
    return {
      periodCount: periods.length,
      avgWeightPct: null,
      fullInvestedPct: null,
      triggeredCount,
      minWeightPct: null,
    };
  }
  const sum = weights.reduce((acc, w) => acc + w, 0);
  const fullCount = weights.filter((w) => w >= 0.999).length;
  const minWeight = Math.min(...weights);
  return {
    periodCount: periods.length,
    avgWeightPct: Math.round((sum / weights.length) * 1000) / 10,
    fullInvestedPct: Math.round((fullCount / weights.length) * 1000) / 10,
    triggeredCount,
    minWeightPct: Math.round(minWeight * 1000) / 10,
  };
}

export function buildReproductionSubtitle(model: VersionComparisonModel): string {
  const baseline = model.baselineRun || model.orderedRuns[0];
  if (!baseline) {
    return '对比各复算版本的参数差异与逐期目标仓位';
  }
  const strategyLabel =
    model.strategyByRunId[baseline.id]?.label || resolveRunStrategyTemplate(baseline).label;
  const effectiveParams = resolveEffectiveRunParams(baseline);
  const market = String(
    effectiveParams.market || baseline.input_market || baseline.target_market || '',
  ).trim();
  const periodCount = model.rows.length || (baseline.periods?.length ?? 0);

  if (model.orderedRuns.length === 1) {
    const parts = [strategyLabel];
    if (market) parts.push(market);
    parts.push(periodCount > 0 ? `共 ${periodCount} 期逐月目标仓位` : '尚未产出逐月目标仓位');
    return parts.join(' · ');
  }

  const titles = model.orderedRuns.map((run) => variantDisplayMeta(run).title);
  const joinedTitles =
    titles.length === 2
      ? `${titles[0]}与${titles[1]}`
      : `${titles.slice(0, -1).join('、')}与${titles[titles.length - 1]}`;
  return `对比 ${joinedTitles} · ${strategyLabel} · 参数差异与逐期目标仓位`;
}

export function buildReproductionPositionChartSpec(
  model: CompareViewModel,
): InteractiveChartSpec | null {
  const completedRuns = model.orderedRuns.filter((r) => r.status === 'complete');
  if (!completedRuns.length || model.rows.length < 2) return null;

  const validRows = model.rows.filter((row) =>
    completedRuns.some((run) => {
      const val = row.targetsByRunId[run.id];
      return typeof val === 'number' && Number.isFinite(val);
    }),
  );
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
    const avgPct = Math.round((sumPct / finiteCount) * 10) / 10;
    positionSeries.push({
      name: variantDisplayMeta(run).title,
      type: 'line',
      axis: 'left',
      unit: '%',
      badge: `均 ${avgPct.toFixed(1)}%`,
      data,
    });
  }

  if (!positionSeries.length) return null;

  const primaryRun =
    (model.baselineRun && completedRuns.find((r) => r.id === model.baselineRun?.id)) ||
    completedRuns[0];
  const primaryStrategy =
    model.strategyByRunId[primaryRun.id] || resolveRunStrategyTemplate(primaryRun);

  const referenceLines = [
    { value: 50, label: '50% 中性仓位', axis: 'left' as const, style: 'dashed' as const },
  ];

  const rangeText = `${periods[0]} 至 ${periods[periods.length - 1]}`;
  const footnote = model.firstDivergencePeriod
    ? `首次分歧期：${model.firstDivergencePeriod}（${model.firstDivergenceCause}） · 共 ${periods.length} 期（${rangeText}）`
    : completedRuns.length >= 2
      ? `各完成版本在全部 ${periods.length} 期（${rangeText}）容差内一致`
      : `共 ${periods.length} 期逐月目标仓位（${rangeText}）`;

  const positionSubtitle = `${primaryStrategy.label} · 逐月目标仓位（0%–100%）`;

  // Optional 2nd view for gf_five_dim_dividend runs showing active & triggered dimension counts
  const gfRun =
    completedRuns.find(
      (run) =>
        run.id === primaryRun.id &&
        (model.strategyByRunId[run.id]?.id || resolveRunStrategyTemplate(run).id) ===
          'gf_five_dim_dividend' &&
        validRows.filter((row) => (row.dimensionWeightsByRunId[run.id] || []).length > 0).length >=
          2,
    ) ||
    completedRuns.find(
      (run) =>
        (model.strategyByRunId[run.id]?.id || resolveRunStrategyTemplate(run).id) ===
          'gf_five_dim_dividend' &&
        validRows.filter((row) => (row.dimensionWeightsByRunId[run.id] || []).length > 0).length >=
          2,
    );

  const positionView: ChartViewSpec = {
    id: 'position',
    label: '目标仓位走势',
    type: 'line',
    subtitle: positionSubtitle,
    footnote,
    x_axis: { categories: periods },
    y_axis: { label: '目标仓位', unit: '%' },
    series: positionSeries,
    reference_lines: referenceLines,
  };

  const extraViews: ChartViewSpec[] = [];

  if (gfRun) {
    const triggeredCounts: Array<number | null> = [];
    const activeCounts: Array<number | null> = [];
    let validDimPeriods = 0;

    for (const row of validRows) {
      const dims = row.dimensionWeightsByRunId[gfRun.id] || [];
      if (!dims.length) {
        triggeredCounts.push(null);
        activeCounts.push(null);
        continue;
      }
      validDimPeriods += 1;
      const activeCount = dims.filter((d) => d.active).length;
      const triggeredCount = dims.filter(
        (d) => d.triggered === true || (d.triggered === null && d.active && d.weight <= 1e-6),
      ).length;
      activeCounts.push(activeCount);
      triggeredCounts.push(triggeredCount);
    }

    if (validDimPeriods >= 2) {
      extraViews.push({
        id: 'dimensions',
        label: '五维度触发统计',
        type: 'bar',
        subtitle: `${variantDisplayMeta(gfRun).title} · 逐月活跃维度数与触发减仓维度数`,
        footnote: '每触发 1 个维度即按该维度等权切入现金；悬停可查看当期活跃与触发维度数',
        x_axis: { categories: periods },
        y_axis: { label: '维度数', unit: '维' },
        series: [
          {
            name: '触发减仓维度数',
            type: 'bar',
            axis: 'left',
            unit: '维',
            data: triggeredCounts,
          },
          {
            name: '活跃维度数',
            type: 'line',
            axis: 'left',
            unit: '维',
            style: 'dashed',
            data: activeCounts,
          },
        ],
      });
    }
  }

  // Optional 3rd view (or 2nd when not GF 5-dim) for honest index_return theory equity curve
  const perf = primaryRun.performance;
  if (hasValidPerformance(perf)) {
    const curvePeriods = perf.theory_curve.map((pt) => pt.period);
    const stratNavSeries = perf.theory_curve.map((pt) =>
      typeof pt.strategy_nav === 'number' && Number.isFinite(pt.strategy_nav)
        ? Math.round(pt.strategy_nav * 10000) / 10000
        : null,
    );
    const benchNavSeries = perf.theory_curve.map((pt) =>
      typeof pt.benchmark_nav === 'number' && Number.isFinite(pt.benchmark_nav)
        ? Math.round(pt.benchmark_nav * 10000) / 10000
        : null,
    );
    extraViews.push({
      id: 'nav',
      label: '理论净值走势',
      type: 'line',
      subtitle: `${variantDisplayMeta(primaryRun).title} · 理论净值对照（基期 1.00，月末信号对应下月收益）`,
      footnote: `收益统计期：${perf.start_period} 至 ${perf.end_period}（共 ${perf.return_periods} 个月）· 现金按零无风险利率计 · 不含交易成本`,
      x_axis: { categories: curvePeriods },
      y_axis: { label: '理论净值' },
      series: [
        {
          name: '策略理论净值',
          type: 'line',
          axis: 'left',
          badge: formatSignedReturnPct(perf.cumulative_return),
          data: stratNavSeries,
        },
        {
          name: '买入持有基准',
          type: 'line',
          axis: 'left',
          is_benchmark: true,
          style: 'dashed',
          badge: formatSignedReturnPct(perf.benchmark_cumulative_return),
          data: benchNavSeries,
        },
      ],
      reference_lines: [
        { value: 1, label: '1.00 基准起点', axis: 'left', style: 'dashed' },
      ],
    });
  }

  const views = extraViews.length > 0 ? [positionView, ...extraViews] : undefined;

  return {
    version: 2,
    type: 'line',
    title: '策略仓位走势图',
    subtitle: positionSubtitle,
    x_axis: { categories: periods },
    y_axis: { label: '目标仓位', unit: '%' },
    series: positionSeries,
    reference_lines: referenceLines,
    footnote,
    ...(views ? { views, default_view: 'position' } : {}),
  };
}

export const SENSITIVITY_METRICS: readonly { key: SensitivityMetricKey; label: string }[] = [
  { key: 'excess_cagr_pct', label: '年化超额' },
  { key: 'max_drawdown_pct', label: '最大回撤' },
  { key: 'sharpe_zero_rf', label: '夏普比率' },
  { key: 'cagr_pct', label: '年化 CAGR' },
];

export function formatSensitivityMetricValue(
  metric: SensitivityMetricKey,
  value: number | null | undefined,
): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  if (metric === 'sharpe_zero_rf') {
    return Math.abs(value) < 1e-9 ? '0.00' : value.toFixed(2);
  }
  if (Math.abs(value) < 1e-9) return '0.00%';
  return `${value > 0 ? '+' : ''}${value.toFixed(2)}%`;
}

export function buildSensitivityGridModel(
  response: SensitivityGridResponse | null | undefined,
  metric: SensitivityMetricKey = 'excess_cagr_pct',
): SensitivityGridModel | null {
  if (
    !response ||
    !Array.isArray(response.windows) ||
    !Array.isArray(response.thresholds) ||
    !response.windows.length ||
    !response.thresholds.length
  ) {
    return null;
  }

  const metricMeta =
    SENSITIVITY_METRICS.find((item) => item.key === metric) || SENSITIVITY_METRICS[0];
  const activeMetric = metricMeta.key;

  const cellMap = new Map<string, SensitivityGridCell>();
  for (const cell of response.cells || []) {
    if (cell && typeof cell.window === 'number' && typeof cell.threshold === 'number') {
      cellMap.set(`${cell.window}:${cell.threshold}`, cell);
    }
  }

  let maxPositiveAbs = 0;
  let maxNegativeAbs = 0;
  let bestCell: { window: number; threshold: number; value: number; formatted: string } | null =
    null;
  let eligibleCount = 0;

  for (const win of response.windows) {
    for (const th of response.thresholds) {
      const raw = cellMap.get(`${win}:${th}`) ?? null;
      if (!raw || !raw.eligible) continue;
      eligibleCount += 1;
      const val = raw[activeMetric];
      if (typeof val !== 'number' || !Number.isFinite(val)) continue;
      if (val > 1e-6) {
        maxPositiveAbs = Math.max(maxPositiveAbs, Math.abs(val));
      } else if (val < -1e-6) {
        maxNegativeAbs = Math.max(maxNegativeAbs, Math.abs(val));
      }
      if (!bestCell || val > bestCell.value) {
        bestCell = {
          window: win,
          threshold: th,
          value: val,
          formatted: formatSensitivityMetricValue(activeMetric, val),
        };
      }
    }
  }

  const baseline = response.baseline ?? null;
  const rows: SensitivityGridRowView[] = response.windows.map((win) => {
    const rowCells: SensitivityCellView[] = response.thresholds.map((th) => {
      const raw = cellMap.get(`${win}:${th}`) ?? null;
      const eligible = Boolean(raw?.eligible);
      const rawVal = eligible && raw ? raw[activeMetric] : null;
      const value = typeof rawVal === 'number' && Number.isFinite(rawVal) ? rawVal : null;
      const formatted = formatSensitivityMetricValue(activeMetric, value);

      let tone: SensitivityCellTone = 'empty';
      let intensity: 1 | 2 | 3 = 1;
      if (eligible && value !== null) {
        if (value > 1e-6) {
          tone = 'positive';
          const ratio = maxPositiveAbs > 0 ? Math.abs(value) / maxPositiveAbs : 0;
          intensity = ratio <= 1 / 3 ? 1 : ratio <= 2 / 3 ? 2 : 3;
        } else if (value < -1e-6) {
          tone = 'negative';
          const ratio = maxNegativeAbs > 0 ? Math.abs(value) / maxNegativeAbs : 0;
          intensity = ratio <= 1 / 3 ? 1 : ratio <= 2 / 3 ? 2 : 3;
        } else {
          tone = 'neutral';
          intensity = 1;
        }
      }

      const isBaseline = Boolean(
        baseline && baseline.window === win && Math.abs(baseline.threshold - th) < 1e-6,
      );
      const isBest = Boolean(
        bestCell && bestCell.window === win && Math.abs(bestCell.threshold - th) < 1e-6,
      );

      const tooltip =
        eligible && raw
          ? `${win} 月 × ${th}% 分位 · 年化超额 ${formatSensitivityMetricValue('excess_cagr_pct', raw.excess_cagr_pct)} · 年化 CAGR ${formatSensitivityMetricValue('cagr_pct', raw.cagr_pct)} · 最大回撤 ${formatSensitivityMetricValue('max_drawdown_pct', raw.max_drawdown_pct)} · 夏普 ${formatSensitivityMetricValue('sharpe_zero_rf', raw.sharpe_zero_rf)} · 均仓 ${formatKpiPct(raw.avg_weight_pct)}${isBaseline ? ' · 当前基线' : ''}${isBest ? ' · 网格最优' : ''}`
          : `${win} 月 × ${th}% 分位 · 不可评估${raw?.error ? `：${raw.error}` : ''}`;

      return {
        window: win,
        threshold: th,
        eligible,
        value,
        formatted,
        tone,
        intensity,
        isBaseline,
        isBest,
        tooltip,
        raw,
      };
    });
    return {
      window: win,
      label: `${win} 月`,
      cells: rowCells,
    };
  });

  return {
    metric: activeMetric,
    metricLabel: metricMeta.label,
    windows: [...response.windows],
    thresholds: [...response.thresholds],
    rows,
    bestCell,
    baselineCell: baseline ? { window: baseline.window, threshold: baseline.threshold } : null,
    eligibleCount,
    totalCount: response.windows.length * response.thresholds.length,
  };
}

export function RsiReproductionCompare({
  runs,
  comparison,
  loading,
  error,
  onRetry,
  onTriggerCompare,
  draftId,
  sensitivityFetcher,
  onApplySensitivityParams,
}: RsiReproductionCompareProps) {
  const [rowFilter, setRowFilter] = useState<'all' | 'divergent'>('all');
  const [sensMetric, setSensMetric] = useState<SensitivityMetricKey>('excess_cagr_pct');
  const [sensResult, setSensResult] = useState<SensitivityGridResponse | null>(null);
  const [sensLoading, setSensLoading] = useState(false);
  const [sensError, setSensError] = useState<string | null>(null);
  const [selectedCellKey, setSelectedCellKey] = useState<string | null>(null);
  const sensAbortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    return () => {
      sensAbortRef.current?.abort();
    };
  }, []);

  const model = useMemo(
    () => computeVersionComparisonModel(runs, comparison),
    [runs, comparison],
  );

  const baselineKpis = useMemo(
    () => computeReproductionKpis(model.baselineRun ?? undefined),
    [model.baselineRun],
  );

  const positionChartSpec = useMemo(
    () => buildReproductionPositionChartSpec(model),
    [model],
  );

  const dynamicSubtitle = useMemo(() => buildReproductionSubtitle(model), [model]);

  const sensitivityModel = useMemo(
    () => buildSensitivityGridModel(sensResult, sensMetric),
    [sensResult, sensMetric],
  );

  const selectedSensitivityCell = useMemo((): SensitivityCellView | null => {
    if (!sensitivityModel) return null;
    const flatCells = sensitivityModel.rows.flatMap((row) => row.cells);
    if (selectedCellKey) {
      const hit = flatCells.find((c) => `${c.window}:${c.threshold}` === selectedCellKey);
      if (hit && hit.eligible) return hit;
    }
    if (sensitivityModel.bestCell) {
      const bestHit = flatCells.find(
        (c) =>
          c.window === sensitivityModel.bestCell?.window &&
          c.threshold === sensitivityModel.bestCell?.threshold &&
          c.eligible,
      );
      if (bestHit) return bestHit;
    }
    if (sensitivityModel.baselineCell) {
      const baseHit = flatCells.find(
        (c) =>
          c.window === sensitivityModel.baselineCell?.window &&
          c.threshold === sensitivityModel.baselineCell?.threshold &&
          c.eligible,
      );
      if (baseHit) return baseHit;
    }
    return flatCells.find((c) => c.eligible) || null;
  }, [sensitivityModel, selectedCellKey]);

  const handleRunSensitivity = useCallback(async () => {
    const resolvedDraftId = draftId || '';
    if (!resolvedDraftId && !sensitivityFetcher) return;
    sensAbortRef.current?.abort();
    const controller = new AbortController();
    sensAbortRef.current = controller;
    setSensLoading(true);
    setSensError(null);

    const baseRun = model.baselineRun;
    const baseStrategy = baseRun
      ? model.strategyByRunId[baseRun.id]?.id || resolveRunStrategyTemplate(baseRun).id
      : undefined;
    const payload: SensitivityGridRequest = {
      variant:
        baseRun?.variant === 'migration' || baseRun?.variant === 'innovation'
          ? baseRun.variant
          : 'original',
      ...(baseStrategy ? { strategy_template: baseStrategy } : {}),
    };

    try {
      const response = sensitivityFetcher
        ? await sensitivityFetcher(resolvedDraftId, payload, controller.signal)
        : await request<SensitivityGridResponse>(
            `/${encodeURIComponent(resolvedDraftId)}/rsi/reproduction/sensitivity`,
            controller.signal,
            payload,
            'POST',
          );
      if (controller.signal.aborted) return;
      setSensResult(response);
      const best = response.best_excess_cell || response.best_sharpe_cell || response.best_drawdown_cell;
      if (best && best.eligible) {
        setSelectedCellKey(`${best.window}:${best.threshold}`);
      } else if (response.baseline) {
        setSelectedCellKey(`${response.baseline.window}:${response.baseline.threshold}`);
      } else {
        setSelectedCellKey(null);
      }
    } catch (err) {
      if (controller.signal.aborted) return;
      const message =
        err instanceof Error && err.message
          ? err.message
          : '参数敏感性网格计算失败，请确认已完成 M2-B 月度数据核验';
      setSensError(message);
    } finally {
      if (!controller.signal.aborted) {
        setSensLoading(false);
      }
    }
  }, [draftId, sensitivityFetcher, model.baselineRun, model.strategyByRunId]);

  const isSingleRun = model.orderedRuns.length === 1;

  const displayRows = useMemo(() => {
    if (rowFilter !== 'divergent') return model.rows;
    if (isSingleRun && model.baselineRun) {
      const baseId = model.baselineRun.id;
      return model.rows.filter((row) => {
        const trig = row.triggeredByRunId[baseId];
        if (typeof trig === 'boolean') return trig;
        const target = row.targetsByRunId[baseId];
        return typeof target === 'number' && target < 0.999;
      });
    }
    return model.rows.filter((r) => r.diffFields.length > 0);
  }, [rowFilter, isSingleRun, model.baselineRun, model.rows]);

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
  const candidateRuns = model.orderedRuns.filter((r) => r.id !== model.baselineRun?.id);
  const baselineTitle = model.baselineRun ? variantDisplayMeta(model.baselineRun).title : '基准版本';
  const baselinePerformance = hasValidPerformance(model.baselineRun?.performance)
    ? model.baselineRun.performance
    : null;

  const expectedSlots: Array<{ variant: 'original' | 'migration' | 'innovation'; fallbackTitle: string }> = [
    { variant: 'original', fallbackTitle: 'H00922.CSI 原版' },
    { variant: 'migration', fallbackTitle: 'HSSCSOY 迁移' },
    { variant: 'innovation', fallbackTitle: '创新版' },
  ];

  const paramDiffStripItems = candidateRuns.flatMap((run) => {
    const title = variantDisplayMeta(run).title;
    return (model.paramDiffsByRunId[run.id] || []).map((diff) => ({
      runId: run.id,
      title,
      ...diff,
    }));
  });

  const renderPeriodTargetCell = (runId: string, row: PeriodCompareRow) => {
    const target = row.targetsByRunId[runId];
    const sectorWeights = row.sectorWeightsByRunId[runId] || [];
    const factorBreakdown = row.factorBreakdownByRunId[runId] || [];
    const dimensionWeights = row.dimensionWeightsByRunId[runId] || [];

    if (!sectorWeights.length && !factorBreakdown.length && !dimensionWeights.length) {
      return formatTargetPct(target);
    }

    const visibleSectors = sectorWeights.slice(0, 5);
    const extraSectors = sectorWeights.slice(5);
    const visibleFactors = factorBreakdown.slice(0, 4);
    const extraFactors = factorBreakdown.slice(4);

    return (
      <div className="rsi-compare-cell-stack">
        <span>{formatTargetPct(target)}</span>
        {dimensionWeights.length > 0 ? (
          <div className="rsi-period-badges" data-rsi-dimension-weights="">
            {dimensionWeights.map((item) => {
              const weightText = formatTargetPct(item.weight);
              return (
                <span
                  key={item.dimension}
                  className="rsi-period-chip rsi-dim-weight-chip"
                  data-rsi-dim-chip={item.dimension}
                  data-triggered={
                    item.triggered === true ? 'true' : item.triggered === false ? 'false' : undefined
                  }
                  data-tooltip={item.tooltip}
                >
                  <span className="rsi-period-chip-label">{item.label}</span>
                  <span className="rsi-period-chip-val">{weightText}</span>
                </span>
              );
            })}
          </div>
        ) : null}
        {visibleSectors.length > 0 ? (
          <div className="rsi-period-badges" data-rsi-sector-weights="">
            {visibleSectors.map((item) => {
              const weightText = formatTargetPct(item.weight);
              const tip = `${item.sector}：${weightText}`;
              return (
                <span key={item.sector} className="rsi-period-chip" data-tooltip={tip}>
                  <span className="rsi-period-chip-label">{item.sector}</span>
                  <span className="rsi-period-chip-val">{weightText}</span>
                </span>
              );
            })}
            {extraSectors.length > 0 ? (
              <span
                className="rsi-period-chip"
                data-tooltip={extraSectors.map((s) => `${s.sector}: ${formatTargetPct(s.weight)}`).join(' · ')}
              >
                <span className="rsi-period-chip-val">+{extraSectors.length}</span>
              </span>
            ) : null}
          </div>
        ) : null}
        {visibleFactors.length > 0 ? (
          <div className="rsi-period-badges" data-rsi-factor-breakdown="">
            {visibleFactors.map((item) => {
              const scoreText = formatFactorScore(item.value);
              const sign =
                typeof item.value === 'number' && item.value > 0
                  ? 'pos'
                  : typeof item.value === 'number' && item.value < 0
                    ? 'neg'
                    : undefined;
              const tip = `${item.factor}：${scoreText}`;
              return (
                <span key={item.factor} className="rsi-period-chip" data-tooltip={tip}>
                  <span className="rsi-period-chip-label">{item.factor}</span>
                  <span className="rsi-period-chip-val" data-sign={sign}>
                    {scoreText}
                  </span>
                </span>
              );
            })}
            {extraFactors.length > 0 ? (
              <span
                className="rsi-period-chip"
                data-tooltip={extraFactors.map((f) => `${f.factor}: ${formatFactorScore(f.value)}`).join(' · ')}
              >
                <span className="rsi-period-chip-val">+{extraFactors.length}</span>
              </span>
            ) : null}
          </div>
        ) : null}
      </div>
    );
  };

  const emptySlotCount = expectedSlots.filter(
    (slot) => !model.orderedRuns.some((r) => r.variant === slot.variant),
  ).length;
  const divergenceState =
    completedRuns.length < 2
      ? 'insufficient'
      : model.firstDivergencePeriod
        ? 'divergent'
        : 'aligned';

  return (
    <section
      className="rsi-m2-section"
      aria-label="M3 三版本策略复现对比"
      data-rsi-reproduction-compare=""
    >
      {/* Whisper-quiet 1-line editorial context & inline divergence status (zero duplicate title/banner) */}
      <div className="rsi-repro-context-bar">
        <p className="rsi-m2-subtitle" data-rsi-repro-subtitle="" data-tooltip={dynamicSubtitle}>
          {dynamicSubtitle}
        </p>
        <div
          className="rsi-repro-status-pill"
          data-rsi-divergence-banner={divergenceState}
          data-tone={
            divergenceState === 'divergent'
              ? 'warning'
              : divergenceState === 'aligned'
                ? 'success'
                : 'info'
          }
          data-tooltip={
            divergenceState === 'divergent'
              ? `首次分歧 ${model.firstDivergencePeriod} · ${model.firstDivergenceCause} · 累计分歧 ${model.divergentCount} 期（仓位/动作变化 ${model.actionChangedCount} 期）`
              : divergenceState === 'aligned'
                ? `全部 ${model.rows.length} 期目标仓位与触发状态容差内一致`
                : `已完成 ${completedRuns.length} 个版本，满 2 版自动定位首次分歧`
          }
        >
          <Badge
            tone={
              divergenceState === 'divergent'
                ? 'warning'
                : divergenceState === 'aligned'
                  ? 'success'
                  : 'neutral'
            }
          >
            {divergenceState === 'divergent'
              ? `首次分歧 ${model.firstDivergencePeriod} · ${model.divergentCount} 期`
              : divergenceState === 'aligned'
                ? '冻结容差内一致'
                : `单版本基线 (${completedRuns.length})`}
          </Badge>
        </div>
      </div>

      {/* Quant Summary KPI Strip (flat 4-column hairline, zero vertical dividers) */}
      <div className="rsi-repro-kpis" data-rsi-repro-kpis="">
        <div className="rsi-repro-kpi-item">
          <span className="rsi-repro-kpi-label">平均目标仓位</span>
          <span className="rsi-repro-kpi-value">{formatKpiPct(baselineKpis.avgWeightPct)}</span>
          <span className="rsi-repro-kpi-sub">
            复算 {baselineKpis.periodCount} 期 · 最低 {formatKpiPct(baselineKpis.minWeightPct)}
          </span>
        </div>
        <div className="rsi-repro-kpi-item">
          <span className="rsi-repro-kpi-label">满仓期占比</span>
          <span className="rsi-repro-kpi-value">{formatKpiPct(baselineKpis.fullInvestedPct)}</span>
          <span className="rsi-repro-kpi-sub">目标仓位 ≥ 99.9%</span>
        </div>
        <div className="rsi-repro-kpi-item">
          <span className="rsi-repro-kpi-label">触发减仓 / 空仓</span>
          <span className="rsi-repro-kpi-value">
            {baselineKpis.periodCount > 0
              ? `${baselineKpis.triggeredCount} / ${baselineKpis.periodCount} 期`
              : '--'}
          </span>
          <span className="rsi-repro-kpi-sub rsi-m2-ellipsis" data-tooltip={`基准：${baselineTitle}`}>
            基准 {baselineTitle}
          </span>
        </div>
        <div className="rsi-repro-kpi-item">
          <span className="rsi-repro-kpi-label">
            {completedRuns.length < 2
              ? '版本对照状态'
              : model.firstDivergencePeriod
                ? '首次分歧期'
                : '版本对照状态'}
          </span>
          <span
            className="rsi-repro-kpi-value"
            data-tone={
              completedRuns.length < 2
                ? undefined
                : model.firstDivergencePeriod
                  ? 'warning'
                  : 'success'
            }
          >
            {completedRuns.length < 2
              ? '单版本基线'
              : model.firstDivergencePeriod
                ? model.firstDivergencePeriod
                : '版本一致'}
          </span>
          <span
            className="rsi-repro-kpi-sub rsi-m2-ellipsis"
            data-tooltip={
              completedRuns.length < 2
                ? `已完成 ${completedRuns.length} 个版本 · 满 2 版自动定位分歧`
                : model.firstDivergencePeriod
                  ? `${model.firstDivergenceCause} · 累计分歧 ${model.divergentCount} 期`
                  : `全部 ${model.rows.length} 期容差内一致`
            }
          >
            {completedRuns.length < 2
              ? `已完成 ${completedRuns.length} 版 · 满 2 版自动比对`
              : model.firstDivergencePeriod
                ? `分歧 ${model.divergentCount} 期 · ${model.firstDivergenceCause}`
                : `全部 ${model.rows.length} 期容差内一致`}
          </span>
        </div>
      </div>

      {/* Interactive Monthly Strategy Position Timeline Chart */}
      {positionChartSpec ? (
        <div className="rsi-repro-chart-section" data-rsi-repro-chart="">
          <FinGPTInteractiveChart spec={positionChartSpec} compact wide />
        </div>
      ) : null}

      {/* V3 Ultra-Minimalist Theory Performance KPIs & Year-by-Year Benchmark Table */}
      {baselinePerformance ? (
        <div className="rsi-repro-perf" data-rsi-repro-performance="">
          <div className="rsi-repro-perf-head">
            <h4 className="rsi-repro-perf-title">理论绩效与年度收益对照</h4>
            <span
              className="rsi-repro-perf-meta rsi-m2-num-inline"
              data-tooltip={`严格零前视：月末信号作用于下月指数收益（${baselinePerformance.start_period} 至 ${baselinePerformance.end_period}，共 ${baselinePerformance.return_periods} 个月）`}
            >
              {baselinePerformance.start_period} 至 {baselinePerformance.end_period} ·{' '}
              {baselinePerformance.return_periods} 个月 · 年化波动{' '}
              {formatKpiPct(baselinePerformance.annual_volatility * 100)} · 夏普{' '}
              {formatPerformanceRatio(baselinePerformance.sharpe_zero_rf)}
            </span>
          </div>

          <div className="rsi-repro-kpis" data-rsi-repro-perf-kpis="">
            <div className="rsi-repro-kpi-item">
              <span className="rsi-repro-kpi-label">策略年化 CAGR</span>
              <span
                className={`rsi-repro-kpi-value ${signedReturnToneClass(baselinePerformance.cagr)}`.trim()}
              >
                {formatSignedReturnPct(baselinePerformance.cagr)}
              </span>
              <span className="rsi-repro-kpi-sub">
                买入持有 {formatSignedReturnPct(baselinePerformance.benchmark_cagr)}
              </span>
            </div>
            <div className="rsi-repro-kpi-item">
              <span className="rsi-repro-kpi-label">最大回撤</span>
              <span
                className={`rsi-repro-kpi-value ${signedReturnToneClass(baselinePerformance.max_drawdown)}`.trim()}
              >
                {formatSignedReturnPct(baselinePerformance.max_drawdown)}
              </span>
              <span className="rsi-repro-kpi-sub">
                买入持有 {formatSignedReturnPct(baselinePerformance.benchmark_max_drawdown)}
              </span>
            </div>
            <div className="rsi-repro-kpi-item">
              <span className="rsi-repro-kpi-label">回撤压缩幅度</span>
              <span
                className={`rsi-repro-kpi-value ${signedReturnToneClass(baselinePerformance.drawdown_reduction_pct)}`.trim()}
              >
                {formatDrawdownReductionPct(baselinePerformance.drawdown_reduction_pct)}
              </span>
              <span className="rsi-repro-kpi-sub">
                年化波动 {formatKpiPct(baselinePerformance.annual_volatility * 100)} vs 基准{' '}
                {formatKpiPct(baselinePerformance.benchmark_annual_volatility * 100)}
              </span>
            </div>
            <div className="rsi-repro-kpi-item">
              <span className="rsi-repro-kpi-label">相对买入持有超额</span>
              <span
                className={`rsi-repro-kpi-value ${signedReturnToneClass(baselinePerformance.excess_cumulative_return)}`.trim()}
              >
                {formatSignedReturnPct(baselinePerformance.excess_cumulative_return)}
              </span>
              <span className="rsi-repro-kpi-sub">
                累计 {formatSignedReturnPct(baselinePerformance.cumulative_return)} vs{' '}
                {formatSignedReturnPct(baselinePerformance.benchmark_cumulative_return)}
              </span>
            </div>
          </div>

          {Array.isArray(baselinePerformance.annual_returns) &&
          baselinePerformance.annual_returns.length > 0 ? (
            <div
              className="market-table-scroll rsi-repro-annual-scroll"
              tabIndex={0}
              role="region"
              aria-label="分年度收益对照表"
            >
              <table
                className="rsi-compare-table rsi-repro-annual-table"
                data-rsi-repro-annual-table=""
              >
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
                <tbody>
                  {baselinePerformance.annual_returns.map((yr) => (
                    <tr key={yr.year} data-annual-year={yr.year}>
                      <td className="rsi-m2-num-inline">{yr.year}</td>
                      <td className="is-num">{yr.months}</td>
                      <td
                        className={`is-num ${signedReturnToneClass(yr.strategy_return)}`.trim()}
                      >
                        {formatSignedReturnPct(yr.strategy_return)}
                      </td>
                      <td
                        className={`is-num ${signedReturnToneClass(yr.benchmark_return)}`.trim()}
                      >
                        {formatSignedReturnPct(yr.benchmark_return)}
                      </td>
                      <td
                        className={`is-num ${signedReturnToneClass(yr.excess_return)}`.trim()}
                      >
                        {formatSignedReturnPct(yr.excess_return)}
                      </td>
                      <td className="is-num">{formatTargetPct(yr.avg_weight)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
        </div>
      ) : null}

      {/* V3 Ultra-Minimalist 2D Parameter Grid Sensitivity Matrix (Window x Threshold) */}
      <div className="rsi-repro-sensitivity" data-rsi-param-sensitivity="">
        <div className="rsi-sens-head">
          <div className="rsi-sens-head-main">
            <h4 className="rsi-repro-perf-title">参数敏感性矩阵</h4>
            <div
              className="rsi-sens-metric-tabs"
              role="tablist"
              aria-label="参数敏感性指标切换"
              data-rsi-sensitivity-metrics=""
            >
              {SENSITIVITY_METRICS.map((item) => (
                <button
                  key={item.key}
                  type="button"
                  role="tab"
                  className="rsi-sens-metric-tab"
                  aria-selected={sensMetric === item.key}
                  data-metric-tab={item.key}
                  onClick={() => setSensMetric(item.key)}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </div>
          <Button
            size="sm"
            variant="secondary"
            pending={sensLoading}
            disabled={(!draftId && !sensitivityFetcher) || sensLoading}
            data-rsi-sensitivity-run=""
            data-tooltip={
              draftId || sensitivityFetcher
                ? '基于已核验月度数据只读评估 2D 滚动窗口 × 分位阈值网格（严格零前视）'
                : '需关联研究项目草稿后运行敏感性网格'
            }
            onClick={() => {
              void handleRunSensitivity();
            }}
          >
            运行敏感性网格
          </Button>
        </div>

        {sensError ? <StatusBanner tone="danger">{sensError}</StatusBanner> : null}

        {sensitivityModel ? (
          <>
            <div className="rsi-sens-meta" data-rsi-sensitivity-summary="">
              <span className="rsi-m2-subtitle">
                {STRATEGY_TEMPLATE_LABELS[sensResult?.strategy_template || ''] ||
                  sensResult?.strategy_template ||
                  '策略模板'}
                {sensResult?.market ? ` · ${sensResult.market}` : ''}
                {` · 可评估 ${sensitivityModel.eligibleCount} / ${sensitivityModel.totalCount} 格`}
              </span>
              <span className="rsi-sens-legend rsi-m2-subtitle">
                底划线为当前基线 · 框线为{sensitivityModel.metricLabel}最优
              </span>
            </div>

            <div
              className="market-table-scroll rsi-sens-scroll"
              tabIndex={0}
              role="region"
              aria-label="参数敏感性矩阵表"
            >
              <table className="rsi-sens-matrix" data-rsi-sensitivity-table="">
                <thead>
                  <tr>
                    <th scope="col" className="rsi-sens-corner">
                      滚动窗口 \ 分位阈值
                    </th>
                    {sensitivityModel.thresholds.map((th) => (
                      <th key={th} scope="col" className="is-num">
                        {th}%
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {sensitivityModel.rows.map((row) => (
                    <tr key={row.window} data-sens-window={row.window}>
                      <th scope="row" className="rsi-sens-row-head">
                        {row.label}
                      </th>
                      {row.cells.map((cell) => {
                        const isSelected = Boolean(
                          selectedSensitivityCell &&
                            selectedSensitivityCell.window === cell.window &&
                            selectedSensitivityCell.threshold === cell.threshold,
                        );
                        return (
                          <td key={`${cell.window}-${cell.threshold}`}>
                            <button
                              type="button"
                              className="rsi-sens-cell"
                              data-rsi-sens-cell={`${cell.window}x${cell.threshold}`}
                              data-tone={cell.tone}
                              data-intensity={String(cell.intensity)}
                              data-baseline={cell.isBaseline ? 'true' : undefined}
                              data-best={cell.isBest ? 'true' : undefined}
                              data-selected={isSelected ? 'true' : undefined}
                              data-tooltip={cell.tooltip}
                              disabled={!cell.eligible}
                              onClick={() => setSelectedCellKey(`${cell.window}:${cell.threshold}`)}
                            >
                              {cell.formatted}
                            </button>
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="rsi-sens-inspector" data-rsi-sensitivity-inspector="">
              {selectedSensitivityCell?.raw ? (
                <span className="rsi-sens-inspector-copy rsi-m2-num-inline">
                  已选 {selectedSensitivityCell.window} 月 × {selectedSensitivityCell.threshold}% 分位 · 年化超额{' '}
                  {formatSensitivityMetricValue(
                    'excess_cagr_pct',
                    selectedSensitivityCell.raw.excess_cagr_pct,
                  )}{' '}
                  · CAGR{' '}
                  {formatSensitivityMetricValue('cagr_pct', selectedSensitivityCell.raw.cagr_pct)} · 最大回撤{' '}
                  {formatSensitivityMetricValue(
                    'max_drawdown_pct',
                    selectedSensitivityCell.raw.max_drawdown_pct,
                  )}{' '}
                  · 夏普{' '}
                  {formatSensitivityMetricValue(
                    'sharpe_zero_rf',
                    selectedSensitivityCell.raw.sharpe_zero_rf,
                  )}{' '}
                  · 均仓 {formatKpiPct(selectedSensitivityCell.raw.avg_weight_pct)}
                </span>
              ) : (
                <span className="rsi-m2-subtitle">当前网格无可套用的有效参数组合。</span>
              )}
              <Button
                size="sm"
                variant="primary"
                data-rsi-sensitivity-apply=""
                disabled={!selectedSensitivityCell?.eligible || !onApplySensitivityParams}
                data-tooltip={
                  selectedSensitivityCell?.eligible && onApplySensitivityParams
                    ? `一键套用 ${selectedSensitivityCell.window} 月 × ${selectedSensitivityCell.threshold}% 分位至创新版复算参数`
                    : '选择有效网格单元后即可一键套用参数'
                }
                onClick={() => {
                  if (selectedSensitivityCell?.eligible && onApplySensitivityParams) {
                    onApplySensitivityParams({
                      window: selectedSensitivityCell.window,
                      threshold: selectedSensitivityCell.threshold,
                    });
                  }
                }}
              >
                套用此参数
              </Button>
            </div>
          </>
        ) : !sensLoading && !sensError ? (
          <p className="rsi-m2-subtitle" data-rsi-sensitivity-empty="">
            点击「运行敏感性网格」评估不同滚动窗口与分位阈值组合的严格零前视绩效表现。
          </p>
        ) : null}
      </div>

      {/* 3-Version Summary Columns (flat hairline, slim strip when 1 slot is unrun) */}
      <div
        className="rsi-compare-versions"
        data-rsi-compare-versions=""
        data-single-run={isSingleRun ? 'true' : undefined}
        data-unrun-count={String(emptySlotCount)}
      >
        {expectedSlots.map((slot) => {
          const matched = model.orderedRuns.find((r) => r.variant === slot.variant);
          if (!matched) {
            return (
              <div
                key={slot.variant}
                className="rsi-compare-version-col rsi-compare-version-col-empty"
                data-variant-slot={slot.variant}
                data-empty="true"
              >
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
          const effectiveParams = resolveEffectiveRunParams(matched);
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
                <div className="rsi-compare-version-badges">
                  <Badge tone="neutral" data-rsi-strategy-badge={strategy.id}>
                    {strategy.label}
                  </Badge>
                  <Badge tone={statusTone}>
                    {matched.status === 'complete' ? '已完成' : matched.status === 'partial' ? '部分完成' : '已阻塞'}
                  </Badge>
                </div>
              </div>
              <dl className="rsi-compare-param-list">
                <dt>标的</dt>
                <dd>{String(effectiveParams.market || matched.input_market || '--')}</dd>
                {strategy.id === 'composite_score_timing' ? (
                  <>
                    <dt>看多阈值</dt>
                    <dd>{formatParamValue('bullish_threshold', effectiveParams.bullish_threshold ?? 0.5)}</dd>
                    <dt>看空阈值</dt>
                    <dd>{formatParamValue('bearish_threshold', effectiveParams.bearish_threshold ?? -0.5)}</dd>
                    <dt>中性仓位</dt>
                    <dd>{formatParamValue('neutral_weight', effectiveParams.neutral_weight ?? 0.5)}</dd>
                    <dt>覆盖期数</dt>
                    <dd>{periods.length ? `${periods.length} 期` : '--'}</dd>
                  </>
                ) : strategy.id === 'sector_rotation_top_k' ? (
                  <>
                    <dt>Top-K 行业数</dt>
                    <dd>{formatParamValue('top_k', effectiveParams.top_k ?? 5)}</dd>
                    <dt>最低入选得分</dt>
                    <dd>{formatParamValue('min_score', effectiveParams.min_score)}</dd>
                    {Array.isArray(effectiveParams.universe_fields) ? (
                      <>
                        <dt>行业候选池</dt>
                        <dd>{formatParamValue('universe_fields', effectiveParams.universe_fields)}</dd>
                      </>
                    ) : null}
                    <dt>覆盖期数</dt>
                    <dd>{periods.length ? `${periods.length} 期` : '--'}</dd>
                  </>
                ) : strategy.id === 'gf_five_dim_dividend' ? (
                  <>
                    <dt>滚动窗口</dt>
                    <dd>{formatParamValue('window_months', effectiveParams.window_months ?? 60)}</dd>
                    <dt>分位阈值</dt>
                    <dd>{formatParamValue('pct_threshold', effectiveParams.pct_threshold ?? 0.8)}</dd>
                    <dt>MFI 超卖阈值</dt>
                    <dd>{formatParamValue('mfi_oversold', effectiveParams.mfi_oversold ?? 20)}</dd>
                    <dt>启用维度</dt>
                    <dd
                      className="rsi-m2-ellipsis"
                      data-tooltip={formatParamValue(
                        'enabled_dimensions',
                        effectiveParams.enabled_dimensions ?? GF_DIMENSION_ORDER,
                      )}
                    >
                      {formatParamValue(
                        'enabled_dimensions',
                        effectiveParams.enabled_dimensions ?? GF_DIMENSION_ORDER,
                      )}
                    </dd>
                    <dt>触发期数</dt>
                    <dd>
                      {periods.length ? `${triggeredCount} / ${periods.length} 期` : '--'}
                    </dd>
                  </>
                ) : (
                  <>
                    <dt>滚动窗口</dt>
                    <dd>{formatParamValue('window', effectiveParams.window)}</dd>
                    <dt>触发分位</dt>
                    <dd>{formatParamValue('threshold', effectiveParams.threshold)}</dd>
                    {effectiveParams.reduction !== undefined ? (
                      <>
                        <dt>减仓幅度</dt>
                        <dd>{formatParamValue('reduction', effectiveParams.reduction)}</dd>
                      </>
                    ) : null}
                    <dt>触发期数</dt>
                    <dd>
                      {periods.length ? `${triggeredCount} / ${periods.length} 期` : '--'}
                    </dd>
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

      {/* Template Parameter Diff Strip */}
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

      {/* Period-by-Period Target Position Comparison Table */}
      <div className="rsi-compare-table-bar">
        <span className="rsi-m2-subtitle">
          {isSingleRun
            ? `逐期目标仓位明细（共 ${model.rows.length} 期 · 触发减仓 ${baselineKpis.triggeredCount} 期）`
            : `逐期目标仓位对照（共 ${model.rows.length} 期 · 分歧 ${model.divergentCount} 期）`}
        </span>
        <div className="rsi-compare-table-controls">
          {onTriggerCompare && completedRuns.length >= 2 ? (
            <Button
              size="sm"
              variant="ghost"
              data-rsi-trigger-compare=""
              onClick={() => onTriggerCompare(completedRuns.map((r) => r.id))}
            >
              <ShellIcon name="refresh" className="ui-icon" />
              重新生成正式对比记录
            </Button>
          ) : null}
          <SegmentedControl
            label="筛选逐期对比行"
            hideLegend
            size="sm"
            value={rowFilter}
            onChange={(next) => setRowFilter(next as 'all' | 'divergent')}
            options={
              isSingleRun
                ? [
                    { value: 'all', label: '全部期次', badge: model.rows.length },
                    { value: 'divergent', label: '仅看减仓期', badge: baselineKpis.triggeredCount },
                  ]
                : [
                    { value: 'all', label: '全部期次', badge: model.rows.length },
                    { value: 'divergent', label: '仅看分歧期', badge: model.divergentCount },
                  ]
            }
          />
        </div>
      </div>

      {!displayRows.length ? (
        <StateView
          variant="empty"
          title={
            rowFilter === 'divergent'
              ? isSingleRun
                ? '无触发减仓期次'
                : '无分歧期次'
              : '暂无逐期目标仓位数据'
          }
          action={
            rowFilter === 'divergent' ? (
              <Button size="sm" onClick={() => setRowFilter('all')}>
                查看全部期次
              </Button>
            ) : undefined
          }
        >
          {rowFilter === 'divergent'
            ? isSingleRun
              ? '当前基准版本在全部窗口内均保持满仓持有。'
              : '当前对比版本在全部窗口内一致。'
            : '请确认复算状态为「已完成」且包含逐期输出。'}
        </StateView>
      ) : (
        <div
          className="market-table-scroll rsi-compare-table-scroll"
          tabIndex={0}
          role="region"
          aria-label="逐期目标仓位对比表"
        >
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
                <th scope="col">{isSingleRun ? '信号状态' : '分歧字段'}</th>
              </tr>
            </thead>
            <tbody>
              {displayRows.map((row) => {
                const singleTriggered =
                  isSingleRun && model.baselineRun
                    ? row.triggeredByRunId[model.baselineRun.id]
                    : null;
                const singleTarget =
                  isSingleRun && model.baselineRun ? row.targetsByRunId[model.baselineRun.id] : null;
                const singleReduced =
                  singleTriggered === true ||
                  (singleTriggered === null && typeof singleTarget === 'number' && singleTarget < 0.999);
                return (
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
                      <td className="is-num">{renderPeriodTargetCell(model.baselineRun.id, row)}</td>
                    ) : null}
                    {candidateRuns.map((run) => (
                      <td key={`${row.period}-${run.id}-target`} className="is-num">
                        {renderPeriodTargetCell(run.id, row)}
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
                      {isSingleRun ? (
                        singleTarget === null ? (
                          <Badge tone="neutral">--</Badge>
                        ) : singleReduced ? (
                          <Badge tone="warning">触发减仓</Badge>
                        ) : (
                          <Badge tone="success">满仓持有</Badge>
                        )
                      ) : (
                        <span
                          className="rsi-m2-ellipsis"
                          data-tooltip={translateDiffFields(row.diffFields)}
                        >
                          {translateDiffFields(row.diffFields)}
                        </span>
                      )}
                    </td>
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
