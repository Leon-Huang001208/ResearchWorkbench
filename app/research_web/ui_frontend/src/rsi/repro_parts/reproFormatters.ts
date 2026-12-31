import type {
  PeriodCompareRow,
  SensitivityCellView,
  SensitivityGridModel,
  SensitivityMetricKey,
} from './reproTypes';

export const REPRO_GF_DIM_ORDER: readonly string[] = [
  'macro',
  'valuation',
  'crowding',
  'volatility',
  'price_volume',
];

const REPRO_GF_DIM_LABELS: Record<string, string> = {
  macro: '宏观',
  valuation: '估值',
  crowding: '资金',
  volatility: '波动',
  price_volume: '价量',
};

const REPRO_STRATEGY_LABELS: Record<string, string> = {
  pb_lf_60_inclusive_full: 'PB 分位择时',
  composite_score_timing: '多因子综合择时',
  sector_rotation_top_k: '行业轮动 Top-K',
  gf_five_dim_dividend: '广发五维度红利择时',
  technical_indicator_timing: '经典技术指标择时',
};

export function reproFormatKpiPct(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  return `${value.toFixed(1)}%`;
}

export function reproFormatSignedReturnPct(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  const pct = value * 100;
  if (Math.abs(pct) < 1e-9) return '0.00%';
  return `${pct > 0 ? '+' : ''}${pct.toFixed(2)}%`;
}

export function reproFormatTargetPct(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  return `${(value * 100).toFixed(1)}%`;
}

export function reproSignedReturnToneClass(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '';
  if (value > 1e-9) return 'rsi-delta-pos';
  if (value < -1e-9) return 'rsi-delta-neg';
  return '';
}

export function reproFormatFactorScore(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  if (Math.abs(value) < 1e-9) return '0.00';
  return `${value > 0 ? '+' : ''}${value.toFixed(2)}`;
}

export function reproFormatParamValue(key: string, value: unknown): string {
  if (value === null || value === undefined || value === '') return '--';
  if (key === 'strategy_template') return REPRO_STRATEGY_LABELS[String(value)] || String(value);
  if (['threshold', 'pct_threshold', 'reduction', 'bullish_weight', 'neutral_weight', 'bearish_weight'].includes(key)) {
    return typeof value === 'number' && Number.isFinite(value) ? `${(value * 100).toFixed(0)}%` : String(value);
  }
  if (key === 'window' || key === 'window_months') {
    return typeof value === 'number' && Number.isFinite(value) ? `${value} 月` : String(value);
  }
  if (key === 'mfi_oversold') {
    return typeof value === 'number' && Number.isFinite(value) ? (Number.isInteger(value) ? String(value) : value.toFixed(1)) : String(value);
  }
  if (key === 'enabled_dimensions' && Array.isArray(value)) {
    return value.length ? value.map((d) => REPRO_GF_DIM_LABELS[String(d)] || String(d)).join('、') : '--';
  }
  if (key === 'active_only_equal_weight' && typeof value === 'boolean') return value ? '是' : '否';
  if (key === 'top_k') return typeof value === 'number' && Number.isFinite(value) ? `Top ${value}` : String(value);
  if (key === 'bullish_threshold' || key === 'bearish_threshold' || key === 'min_score') {
    return typeof value === 'number' && Number.isFinite(value) ? reproFormatFactorScore(value) : String(value);
  }
  if (key === 'universe_fields' && Array.isArray(value)) return `${value.length} 个行业`;
  if (key === 'factor_weights' && typeof value === 'object') return `${Object.keys(value as Record<string, unknown>).length} 因子`;
  return String(value);
}

export function reproFormatSensitivityVal(
  metric: SensitivityMetricKey,
  value: number | null | undefined,
): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  if (metric === 'sharpe_zero_rf') return Math.abs(value) < 1e-9 ? '0.00' : value.toFixed(2);
  if (Math.abs(value) < 1e-9) return '0.00%';
  return `${value > 0 ? '+' : ''}${value.toFixed(2)}%`;
}

export function resolveSelectedSensitivityCell(
  sensitivityModel: SensitivityGridModel | null,
  selectedCellKey: string | null,
): SensitivityCellView | null {
  if (!sensitivityModel) return null;
  const flatCells = sensitivityModel.rows.flatMap((row) => row.cells);
  if (selectedCellKey) {
    const hit = flatCells.find((c) => `${c.window}:${c.threshold}` === selectedCellKey);
    if (hit?.eligible) return hit;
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
}

export function filterCompareDisplayRows(
  rows: PeriodCompareRow[],
  rowFilter: 'all' | 'divergent',
  isSingleRun: boolean,
  baselineId: string | undefined,
): PeriodCompareRow[] {
  if (rowFilter !== 'divergent') return rows;
  if (isSingleRun && baselineId) {
    return rows.filter((row) => {
      const trig = row.triggeredByRunId[baselineId];
      if (typeof trig === 'boolean') return trig;
      const target = row.targetsByRunId[baselineId];
      return typeof target === 'number' && target < 0.999;
    });
  }
  return rows.filter((r) => r.diffFields.length > 0);
}
