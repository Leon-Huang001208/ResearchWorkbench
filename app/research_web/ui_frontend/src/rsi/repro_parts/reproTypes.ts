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

export type CompareViewModel = VersionComparisonModel;

export interface ReproductionKpis {
  periodCount: number;
  avgWeightPct: number | null;
  fullInvestedPct: number | null;
  triggeredCount: number;
  minWeightPct: number | null;
}
