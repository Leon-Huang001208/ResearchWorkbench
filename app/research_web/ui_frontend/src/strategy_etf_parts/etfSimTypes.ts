export type AnyRow = Record<string, any>;

export type StrategyEtfSimMode = 'static' | 'regime_dynamic';

export interface StrategyEtfRegimeAssets {
  equity: string;
  bond: string;
  gold: string;
  cash: string;
}

export interface StrategyRegimeBucketWeights {
  equity: number;
  bond: number;
  gold: number;
  cash: number;
}

export type StrategyRegimeWeightsMatrix = Record<string, StrategyRegimeBucketWeights>;

export interface StrategyEtfSimHoldingDraft {
  symbol: string;
  name?: string;
  weight_pct: number;
}

export interface StrategyEtfSimDraft {
  name?: string;
  holdings: StrategyEtfSimHoldingDraft[];
}

export interface StrategyEtfSimRunPayload {
  mode?: StrategyEtfSimMode;
  holdings?: Array<{ symbol: string; weight_pct: number }>;
  regime_profile?: 'aggressive' | 'balanced';
  regime_assets?: StrategyEtfRegimeAssets;
  regime_weights_override?: StrategyRegimeWeightsMatrix;
  lookback?: string;
  start_date?: string;
  end_date?: string;
  rebalance_freq: string;
  benchmark: string;
  fee_bps: number;
}

export interface StrategyEtfSimWorkspaceProps {
  loading?: boolean;
  running?: boolean;
  creatingDraft?: boolean;
  error?: string;
  universe?: any | null;
  result?: any | null;
  overview?: any | null;
  alerts?: any | null;
  macroMultiAsset?: any[];
  initialDraft?: StrategyEtfSimDraft | null;
  onRunBacktest?: (payload: StrategyEtfSimRunPayload) => Promise<any> | void;
  onRefreshUniverse?: () => void;
  onCreateReportDraft?: (options?: {
    title?: string;
    profile?: 'aggressive' | 'balanced';
    etf_backtest_snapshot?: any;
  }) => Promise<any> | void;
  onOpenAsset?: (symbol: string) => void;
}

export interface SavedEtfPlan {
  id: string;
  name: string;
  savedAt: string;
  holdings: StrategyEtfSimHoldingDraft[];
  rebalance_freq: string;
  benchmark: string;
  fee_bps: number;
  effectiveRange: string;
  metrics: {
    total_return_pct: number | null;
    cagr_pct: number | null;
    sharpe: number | null;
    calmar: number | null;
    max_drawdown_pct: number | null;
    excess_return_pct: number | null;
  };
}

export type LookbackOption = '1Y' | '3Y' | '5Y' | 'MAX' | 'CUSTOM';
export type RebalanceFreqOption = 'monthly' | 'quarterly' | 'none';

export const NOOP = () => {};
export const SAVED_PLANS_KEY = 'rwb_strategy_etf_saved_plans_v1';
export const MAX_SAVED_PLANS = 3;

export const DEFAULT_HOLDINGS: StrategyEtfSimHoldingDraft[] = [
  { symbol: '510300.SH', name: '沪深300ETF', weight_pct: 35 },
  { symbol: '511260.SH', name: '十年国债ETF', weight_pct: 37 },
  { symbol: '518880.SH', name: '黄金ETF', weight_pct: 19 },
  { symbol: 'CASH_CN', name: '现金(中债1Y)', weight_pct: 9 },
];

export const CANONICAL_REGIMES = [
  { key: 'bull_main_wave', label: '主升浪' },
  { key: 'rebound_rotation', label: '反弹轮动' },
  { key: 'range_chop', label: '震荡轮动' },
  { key: 'bubble_overheat', label: '过热泡沫' },
  { key: 'bear_defensive', label: '熊市防御' },
] as const;

export const REGIME_LABELS: Record<string, string> = {
  bull_main_wave: '主升浪',
  rebound_rotation: '反弹轮动',
  range_chop: '震荡轮动',
  bubble_overheat: '过热泡沫',
  bear_defensive: '熊市防御',
};

export const DEFAULT_REGIME_ASSETS: StrategyEtfRegimeAssets = {
  equity: '510300.SH',
  bond: '511260.SH',
  gold: '518880.SH',
  cash: 'CASH_CN',
};

export const REGIME_BUCKET_OPTIONS: Record<
  keyof StrategyEtfRegimeAssets,
  ReadonlyArray<{ value: string; label: string }>
> = {
  equity: [
    { value: '510300.SH', label: '沪深300ETF (510300.SH)' },
    { value: '510500.SH', label: '中证500ETF (510500.SH)' },
    { value: '512100.SH', label: '中证1000ETF (512100.SH)' },
    { value: '159915.SZ', label: '创业板ETF (159915.SZ)' },
    { value: '510880.SH', label: '红利ETF (510880.SH)' },
    { value: '513100.SH', label: '纳指ETF (513100.SH)' },
    { value: '513180.SH', label: '恒生科技ETF (513180.SH)' },
  ],
  bond: [
    { value: '511260.SH', label: '十年国债ETF (511260.SH)' },
    { value: '511090.SH', label: '30年国债ETF (511090.SH)' },
    { value: '511010.SH', label: '国债ETF (511010.SH)' },
    { value: '511380.SH', label: '可转债ETF (511380.SH)' },
  ],
  gold: [
    { value: '518880.SH', label: '黄金ETF (518880.SH)' },
    { value: '159934.SZ', label: '易方达黄金ETF (159934.SZ)' },
    { value: '518800.SH', label: '国泰黄金ETF (518800.SH)' },
  ],
  cash: [
    { value: 'CASH_CN', label: '现金(中债1Y) (CASH_CN)' },
    { value: '511360.SH', label: '短融ETF (511360.SH)' },
    { value: '511880.SH', label: '银华日利 (511880.SH)' },
    { value: '511990.SH', label: '华宝添益 (511990.SH)' },
  ],
};

export const DEFAULT_REGIME_MATRICES: Record<'aggressive' | 'balanced', StrategyRegimeWeightsMatrix> = {
  aggressive: {
    bull_main_wave: { equity: 85, bond: 5, gold: 5, cash: 5 },
    rebound_rotation: { equity: 70, bond: 12, gold: 10, cash: 8 },
    range_chop: { equity: 40, bond: 32, gold: 18, cash: 10 },
    bubble_overheat: { equity: 20, bond: 40, gold: 25, cash: 15 },
    bear_defensive: { equity: 10, bond: 48, gold: 27, cash: 15 },
  },
  balanced: {
    bull_main_wave: { equity: 65, bond: 18, gold: 10, cash: 7 },
    rebound_rotation: { equity: 52, bond: 25, gold: 13, cash: 10 },
    range_chop: { equity: 30, bond: 38, gold: 20, cash: 12 },
    bubble_overheat: { equity: 15, bond: 45, gold: 25, cash: 15 },
    bear_defensive: { equity: 5, bond: 50, gold: 28, cash: 17 },
  },
};

export const BENCHMARK_OPTIONS = [
  { value: '000300.SH', label: '沪深300 (000300.SH)' },
  { value: '000905.SH', label: '中证500 (000905.SH)' },
  { value: '000852.SH', label: '中证1000 (000852.SH)' },
  { value: '399006.SZ', label: '创业板指 (399006.SZ)' },
  { value: '60_40_CN', label: '股债60/40基准 (60_40_CN)' },
] as const;

export const WARNING_LABELS: Record<string, string> = {
  unadjusted_raw_price_only: '仅使用原始未复权收盘价',
  suspected_unadjusted_split: '检测到疑似未复权拆分跳空',
  known_unadjusted_split: '已知存在历史未复权拆分（缺少复权因子）',
  money_market_off_price_yield: '货币ETF收益通过场外派息体现，净价波动平缓',
  nav_tr_stitched: '已采用 NAV 累计净值重建总回报并拼接最新日线',
  benchmark_60_40_fallback_to_000300: '股债 60/40 基准数据不足，已回退为沪深300',
  missing_bars: '缺少历史日线数据',
  missing_bond_daily_raw: '缺少国债收益率表（bond_daily_raw）',
  missing_bars_daily_raw: '缺少 ETF 日线表（bars_daily_raw）',
  market_regime_daily_missing_defaulted_range_chop: '缺少市场土壤历史表，动态择时已默认使用震荡轮动状态',
};

export const BACKTEST_UNAVAILABLE_REASONS: Record<string, string> = {
  pit_lake_not_found: '未检测到本地 PIT 研究湖，无法运行组合回测。',
  pit_lake_read_error: '读取 PIT 研究湖数据时出现错误，请稍后重试。',
  insufficient_holding_data: '部分标的缺少足够的历史日线数据，无法计算组合收益。',
  insufficient_overlap_dates: '所选标的的共同交易日不足 2 天，无法对齐回测区间。',
  insufficient_window_dates: '指定时间窗口内共同交易日不足 2 天，请放宽回测区间或切换为「全样本」。',
};
