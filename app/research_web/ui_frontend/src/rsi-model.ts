import type { Stage } from './rsi-navigation';

export const actions = {
  extract: '提取证据', verify: '提交核验', check_data: '检查数据', assign_review: '指定复核人',
  reproduce: '复现策略', compare: '比较版本', review: '提交独立意见', decide: '记录研究决定',
  backtest: '运行回测', freeze: '冻结模拟条件', approve: '记录模拟审批', start: '启动模拟',
  event: '登记模拟事件', reconcile: '核对账单', resume: '恢复本次模拟', correct: '追加更正', improve: '审议改进',
  stop: '停止研究与模拟', resume_research: '仅恢复研究',
};
export type Action = keyof typeof actions;
export const steps: Record<Stage, Action[]> = {
  evidence: ['extract', 'verify'], coverage: ['check_data'], reproduction: ['assign_review', 'reproduce', 'compare'],
  review: ['decide'], inbox: ['review'], backtest: ['backtest'], simulation: ['freeze', 'approve', 'start', 'event', 'reconcile', 'resume'],
  improvement: ['correct', 'improve'], controls: ['stop', 'resume_research'],
};
export type Gap = { completed: string; blocked: string; impact: string; resume: string };
export type Ratio = {
  numerator: number;
  denominator: number | null;
  unit?: string;
  pages?: number | null;
  addressed?: number;
  missing?: number[];
};
export type LocalCatalogEntry = {
  rel_path: string;
  broker: string;
  filename: string;
  size_bytes: number;
  modified_at: string;
  imported: boolean;
  root_group?: string;
};
export type LocalCatalogSummary = {
  available: boolean;
  root_label: string;
  brokers: string[];
  items: LocalCatalogEntry[];
  reason?: string;
};
export type BacktestVehicleInfo = {
  symbol: string;
  name: string;
  listed_at: string;
  bar_count: number;
  bar_start: string;
  bar_end: string;
  nav_count: number;
  lot: number;
  currency: string;
  kind?: 'etf' | 'stock' | 'fund';
};
export type CoveragePointInfo = {
  period: string;
  status: 'ready' | 'pending' | 'blocked' | string;
  reason?: string;
  value?: number | null;
  cutoff?: string;
  available_at?: string | null;
  ingested_at?: string | null;
  visible_at?: string | null;
  observed_trading_date?: string | null;
  recorded_at?: string | null;
  provenance_mode?: 'realtime_captured' | 'historical_vintage' | string;
  vintage_grade?: string;
  source_origin?: string;
  post_hoc_export_unverified?: boolean;
  post_hoc_acknowledged?: boolean;
  acknowledgement_reason?: string;
  version?: string;
};
export type GfDimensionId = 'macro' | 'valuation' | 'crowding' | 'volatility' | 'price_volume';

export const GF_FIVE_DIMENSIONS: readonly { id: GfDimensionId; label: string; hint: string }[] = [
  { id: 'macro', label: '宏观', hint: 'CPI 同比 + 1Y 国债 YTM 60月分位' },
  { id: 'valuation', label: '估值', hint: 'PB(LF) 60月分位' },
  { id: 'crowding', label: '资金', hint: '红利基金规模与占比 60月分位' },
  { id: 'volatility', label: '波动', hint: '60日波动率分位 + 全A月度收益' },
  { id: 'price_volume', label: '价量', hint: 'MFI(14) 超卖择时信号' },
];

export const GF_DIMENSION_LABELS: Record<GfDimensionId, string> = {
  macro: '宏观',
  valuation: '估值',
  crowding: '资金',
  volatility: '波动',
  price_volume: '价量',
};

export type DimensionSignalDetail = {
  triggered?: boolean;
  weight?: number;
  detail?: Record<string, unknown>;
};

export type ExtractAiPayload = {
  page_range?: [number, number];
  chunk_pages?: number;
};

export type TechIndicatorId = 'mfi_14' | 'rsi_14' | 'macd_hist' | 'ma_spread';
export type TechSignalMode = 'threshold' | 'sign';

export const TECH_INDICATOR_OPTIONS: readonly {
  id: TechIndicatorId;
  label: string;
  defaultMode: TechSignalMode;
  defaultLower: number;
  defaultUpper: number;
  defaultNeutralWeight: number;
  hint: string;
}[] = [
  {
    id: 'mfi_14',
    label: 'MFI(14) 资金流量',
    defaultMode: 'threshold',
    defaultLower: 20,
    defaultUpper: 80,
    defaultNeutralWeight: 1.0,
    hint: '广发默认阈值模式：≤20 触发空仓，>20 保持满仓',
  },
  {
    id: 'rsi_14',
    label: 'RSI(14) 相对强弱',
    defaultMode: 'threshold',
    defaultLower: 30,
    defaultUpper: 70,
    defaultNeutralWeight: 0.5,
    hint: '默认三态阈值模式：≤30 看空、30–70 中性、≥70 看多',
  },
  {
    id: 'macd_hist',
    label: 'MACD 柱状线',
    defaultMode: 'sign',
    defaultLower: 0,
    defaultUpper: 0,
    defaultNeutralWeight: 0.5,
    hint: '默认符号模式：>0 看多满仓，≤0 看空空仓',
  },
  {
    id: 'ma_spread',
    label: '双均线偏离',
    defaultMode: 'sign',
    defaultLower: 0,
    defaultUpper: 0,
    defaultNeutralWeight: 0.5,
    hint: '默认符号模式：>0 多头满仓，≤0 空头空仓',
  },
];

export const TECH_SIGNAL_MODE_OPTIONS: readonly { id: TechSignalMode; label: string }[] = [
  { id: 'threshold', label: '区间阈值（threshold）' },
  { id: 'sign', label: '正负符号（sign）' },
];

export type StrategyTemplateId =
  | 'pb_lf_60_inclusive_full'
  | 'composite_score_timing'
  | 'sector_rotation_top_k'
  | 'gf_five_dim_dividend'
  | 'technical_indicator_timing';

export type StrategyParams = {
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
  indicator?: TechIndicatorId | string;
  signal_mode?: TechSignalMode | string;
  lower_threshold?: number;
  upper_threshold?: number;
  hold_in_band?: boolean;
  [key: string]: unknown;
};

export type StrategyTemplateMeta = {
  id: StrategyTemplateId;
  label: string;
  description: string;
  defaultParams: Record<string, number | string | readonly string[]>;
  requiredFieldsHint: string;
};

export const RSI_STRATEGY_TEMPLATES: Record<StrategyTemplateId, StrategyTemplateMeta> = {
  pb_lf_60_inclusive_full: {
    id: 'pb_lf_60_inclusive_full',
    label: 'PB 分位择时',
    description: 'PB LF 含当期 60 月按 ≤ 计数，分位 ≥ 80% 下期减仓 20 个百分点，其余满仓',
    defaultParams: { window: 60, threshold: 0.8, reduction: 0.2 },
    requiredFieldsHint: 'pb（可选 volatility）',
  },
  composite_score_timing: {
    id: 'composite_score_timing',
    label: '多因子综合择时',
    description: '基于综合得分或因子加权得分，按看多/看空阈值映射目标仓位',
    defaultParams: {
      bullish_threshold: 0.5,
      bearish_threshold: -0.5,
      bullish_weight: 1.0,
      neutral_weight: 0.5,
      bearish_weight: 0.0,
      score_field: 'composite_score',
    },
    requiredFieldsHint: 'composite_score 或多个已核验因子字段',
  },
  sector_rotation_top_k: {
    id: 'sector_rotation_top_k',
    label: '行业轮动 Top-K',
    description: '按月度行业得分排序等权配置前 K 个行业，低于下限则保留现金',
    defaultParams: { top_k: 5 },
    requiredFieldsHint: '至少 K 个行业得分字段（如 sector_bank, sector_energy）',
  },
  gf_five_dim_dividend: {
    id: 'gf_five_dim_dividend',
    label: '广发五维度红利择时',
    description: '宏观/估值/资金/波动/价量五维度等权择时，触发高分位或超卖信号对应维度切换现金',
    defaultParams: {
      pct_threshold: 0.8,
      window_months: 60,
      mfi_oversold: 20,
      enabled_dimensions: ['macro', 'valuation', 'crowding', 'volatility', 'price_volume'],
    },
    requiredFieldsHint: 'cpi_yoy, cgb_1y_ytm, pb, dividend_fund_aum, dividend_fund_share, volatility, market_return, mfi_14（支持按维度子集配置）',
  },
  technical_indicator_timing: {
    id: 'technical_indicator_timing',
    label: '经典技术指标择时',
    description: '基于 MFI(14)/RSI(14)/MACD 柱状线/双均线偏离等技术指标，按阈值或正负符号月度择时',
    defaultParams: {
      indicator: 'mfi_14',
      signal_mode: 'threshold',
      lower_threshold: 20,
      upper_threshold: 80,
      bullish_weight: 1.0,
      neutral_weight: 1.0,
      bearish_weight: 0.0,
    },
    requiredFieldsHint: 'mfi_14、rsi_14、macd_hist 或 ma_spread（与所选指标一致，月频完整无缺口）',
  },
};

export function isStrategyTemplateId(value: string | null | undefined): value is StrategyTemplateId {
  return Boolean(value && Object.prototype.hasOwnProperty.call(RSI_STRATEGY_TEMPLATES, value));
}

export function getStrategyTemplateMeta(strategy: string | null | undefined): StrategyTemplateMeta | null {
  return isStrategyTemplateId(strategy) ? RSI_STRATEGY_TEMPLATES[strategy] : null;
}

export type DataRule = {
  market?: string;
  strategy?: StrategyTemplateId | string;
  strategy_params?: StrategyParams;
  fields: string[];
  months: number;
  end_month: string;
  frequency?: string;
  decision?: string;
};
export type Evidence = {
  id: string; page: number; locator: string; quote: string; kind: string; key: boolean; rule: string;
  offset?: number; data_rule?: DataRule; inputs?: string; dependencies?: string; method?: string;
  verification: { decision: string; reason?: string; actor?: string; at?: string };
};
export type Entry = {
  question?: string; as_of?: string;
  id: string; action: Action; current?: boolean; mode: string; created_at: string; actor: string; inputs: string[];
  result: {
    status: string; gaps: Gap[]; items?: Evidence[]; coverage?: Ratio; key_verification?: Ratio;
    data_rule?: DataRule;
    rule?: string;
    strategy_template?: StrategyTemplateId | string;
    strategy_label?: string;
    template_params?: StrategyParams;
    fields?: {
      field: string; expected: number; available: number; missing: number;
      available_frequencies?: string[]; missing_reasons?: Record<string, number>; points?: CoveragePointInfo[];
    }[];
    start_month?: string; end_month?: string; as_of?: string;
    source_market?: string; target_market?: string | null; input_market?: string; sample_market_proxy?: boolean;
    parameters?: StrategyParams; tolerance?: { absolute?: number; relative?: number };
    run_ids?: string[]; first_difference?: string | Record<string, unknown> | null; reason?: string;
    parameter_differences?: { run_id: string; changes: Record<string, [unknown, unknown]> }[];
    impact?: { period: string; run_id: string; fields: string[]; values: Record<string, [unknown, unknown]>; action_changed?: boolean }[];
    versions?: {
      variant: string; strategy_template?: StrategyTemplateId | string; strategy_label?: string; template_params?: StrategyParams;
      input_market?: string; sample_market_proxy?: boolean; sample_use?: string;
      parameters?: StrategyParams; tolerance?: { absolute?: number; relative?: number }; coverage_id?: string;
    }[];
    effectiveness?: string; decision?: string; activated?: boolean; requires_revalidation?: boolean;
    start_id?: string; pending?: string[]; reconciled?: boolean; expires_at?: string; invalidated?: boolean;
    started_at?: string; duration?: number; missing_periods?: string[]; missing_days?: number;
    signal?: { id: string; observation_month?: string; period: string; target: number; used: boolean };
    variant?: string; sample_use?: string;
    periods?: {
      period: string; window_start?: string; cutoff?: string; version?: string;
      pb?: number | null; rank?: number | null; percentile?: number | null; triggered?: boolean;
      target?: number | null; target_weight?: number | null;
      composite_score?: number | null; regime?: string;
      factor_breakdown?: Record<string, number | null>;
      sector_weights?: Record<string, number>;
      selected_sectors?: string[];
      sector_scores?: Record<string, number | null>;
      dimension_weights?: Record<string, number>;
      dimension_signals?: Record<string, DimensionSignalDetail>;
      active_dimensions?: string[];
      indicator?: string;
      signal_mode?: string;
      indicator_value?: number | null;
      effective?: string;
    }[];
    performance?: {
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
      annual_returns: {
        year: string;
        months: number;
        strategy_return: number;
        benchmark_return: number;
        excess_return: number;
        avg_weight: number;
      }[];
      theory_curve: {
        period: string;
        strategy_nav: number;
        benchmark_nav: number;
        target_weight: number;
      }[];
    } | null;
    account?: { id: string; cash?: number | null; nav?: number | null } | string | null;
    version?: string; run_id?: string;
    vehicle?: { symbol: string; kind?: string; listed_at?: string; lot?: number; currency?: string; name?: string; nav?: number | null } | null;
    theory?: Record<string, unknown> | null; ledger?: Record<string, unknown> | null;
    differences?: Record<string, unknown> | null; entries?: Record<string, unknown>[]; curve?: Record<string, unknown>[];
    state?: string;
  };
};
export type Snapshot = { superseded?: string[]; isolated_count?: number; mode: string; controls?: Pause; revision: number; draft_id: string; records: Entry[]; allowed_actions: Action[]; gaps: Gap[]; run_ids?: string[] };
export function usableEntries(view: Snapshot) {
  const superseded = new Set(view.superseded);
  return view.records.filter(r => r.current !== false && !superseded.has(r.id)).reverse();
}
export function simulationRuns(view: Snapshot) {
  const superseded = new Set(view.superseded);
  const stop = view.controls;
  const runs = new Map<string, { latest: Entry; stopped: boolean }>();
  for (const row of view.records) {
    if (row.current === false) continue;
    const id = row.action === 'start' ? row.id : row.result.start_id;
    if (!id || !['start', 'resume', 'event', 'reconcile'].includes(row.action)) continue;
    const previous = runs.get(id);
    if (!previous && row.action !== 'start') continue;
    const restarted = ['start', 'resume'].includes(row.action) && row.result.status === 'complete' &&
      row.result.state === 'running' && !!stop?.stop_at && row.created_at > stop.stop_at;
    runs.set(id, { latest: row, stopped: !restarted && (previous?.stopped ?? !!stop?.simulation_paused) });
  }
  return Array.from(runs, ([id, { latest, stopped }]) => {
    const result = latest.result;
    const invalid = superseded.has(id) || result.invalidated || Date.parse(result.expires_at ?? '') <= Date.now();
    const ended = result.state === 'ended';
    const paused = stopped || stop?.research_paused || result.state !== 'running';
    const resumable = !invalid && !ended && paused && !stop?.research_paused && latest.action === 'reconcile' &&
      result.reconciled && (!stop?.stop_at || latest.created_at > stop.stop_at);
    const label = `${result.account} · ${ended ? '已结束' : paused ? '暂停' : '运行中'}${invalid ? ' · 已失效' : ''} · 在途 ${result.pending?.length ?? 0} · ${result.reconciled ? '已对账' : '待对账'} · ${id}`;
    return { id, label, latest, ended, resumable, restricted: invalid || paused };
  }).reverse();
}
export type Pause = { stop_at?: string; research_paused: boolean; simulation_paused: boolean; reason: string };
type Cost = {
  reserved: number; charged: number; status: string; upper_bound: number; failure_charge: number; limit: number;
};
export type Controls = {
  budget?: { reserved: number; charged: number; entries: Record<string, Cost> };
  revision: number; global: Pause; projects: Record<string, Pause>
};
export type Assignment = { assignment_id: string; draft_id: string; expires_at: string; mode: string };
export const modeName = (mode: string) => mode === 'sample' ? '隔离样例' : mode === 'real' ? '真实材料' : '性质未知';
export const statusName = (status: string) => ({ complete: '已完成', partial: '部分完成', blocked: '已阻塞' }[status] ?? status);

function serializeEvidenceItem(item: Evidence): Record<string, unknown> {
  const out: Record<string, unknown> = {
    kind: item.kind,
    page: item.page,
    locator: item.locator,
    quote: item.quote,
    rule: item.rule,
    key: item.key,
  };
  if (typeof item.inputs === 'string') out.inputs = item.inputs;
  if (typeof item.dependencies === 'string') out.dependencies = item.dependencies;
  if (typeof item.method === 'string') out.method = item.method;
  if (item.data_rule && typeof item.data_rule === 'object') {
    const rule: Record<string, unknown> = {
      fields: item.data_rule.fields,
      months: item.data_rule.months,
      end_month: item.data_rule.end_month,
      frequency: item.data_rule.frequency || 'monthly',
      decision: item.data_rule.decision || 'month_end_utc',
    };
    if (item.data_rule.market) rule.market = item.data_rule.market;
    if (item.data_rule.strategy) rule.strategy = item.data_rule.strategy;
    if (
      item.data_rule.strategy_params &&
      typeof item.data_rule.strategy_params === 'object' &&
      Object.keys(item.data_rule.strategy_params).length > 0
    ) {
      rule.strategy_params = item.data_rule.strategy_params;
    }
    out.data_rule = rule;
  }
  return out;
}

export function payloadFor(action: Action, data: FormData, items: Evidence[]): object {
  const value = (key: string) => String(data.get(key) ?? '').trim();
  const list = (key: string) => value(key).split(/[,，\n]/).map(s => s.trim()).filter(Boolean);
  const numeric = (key: string) => Number(value(key));
  const optionalNumeric = (key: string): number | undefined => {
    const raw = value(key);
    if (!raw) return undefined;
    const parsed = Number(raw);
    return Number.isFinite(parsed) ? parsed : undefined;
  };
  const collectTemplateParams = (strategy: string): StrategyParams => {
    const params: StrategyParams = {};
    if (strategy === 'pb_lf_60_inclusive_full') {
      const reduction = optionalNumeric('reduction');
      if (reduction !== undefined) params.reduction = reduction;
    } else if (strategy === 'composite_score_timing') {
      for (const key of ['bullish_threshold', 'bearish_threshold', 'neutral_weight'] as const) {
        const parsed = optionalNumeric(key);
        if (parsed !== undefined) params[key] = parsed;
      }
    } else if (strategy === 'sector_rotation_top_k') {
      for (const key of ['top_k', 'min_score'] as const) {
        const parsed = optionalNumeric(key);
        if (parsed !== undefined) params[key] = parsed;
      }
    } else if (strategy === 'gf_five_dim_dividend') {
      for (const key of ['pct_threshold', 'window_months', 'mfi_oversold'] as const) {
        const parsed = optionalNumeric(key);
        if (parsed !== undefined) params[key] = parsed;
      }
      const dims = Array.from(
        new Set(
          data
            .getAll('enabled_dimensions')
            .flatMap(entry => String(entry).split(/[,，\n]/))
            .map(s => s.trim())
            .filter(Boolean),
        ),
      );
      if (dims.length > 0) params.enabled_dimensions = dims;
    } else if (strategy === 'technical_indicator_timing') {
      const indicator = value('indicator');
      if (indicator) params.indicator = indicator;
      const signalMode = value('signal_mode');
      if (signalMode) params.signal_mode = signalMode;
      for (const key of [
        'lower_threshold',
        'upper_threshold',
        'bullish_weight',
        'neutral_weight',
        'bearish_weight',
      ] as const) {
        const parsed = optionalNumeric(key);
        if (parsed !== undefined) params[key] = parsed;
      }
      const holdInBand = value('hold_in_band');
      if (holdInBand === 'yes') params.hold_in_band = true;
      else if (holdInBand === 'no') params.hold_in_band = false;
    }
    return params;
  };
  const date = () => new Date(value('expires_at')).toISOString();
  const decision = value('decision'), reason = value('reason'), start_id = value('start_id');
  const sample_use = value('sample_use'), extract_id = value('extract_id');
  const trade = (prefix: string) => {
    const row: Record<string, string | boolean | number> = {};
    for (const field of ['kind', 'order_id', 'signal_id', 'date', 'trading_day', 'suspended', 'price', 'quantity', 'fx', 'fee', 'tax', 'slippage', 'per_share', 'index_return']) {
      const v = value(prefix + field);
      if (v) row[field] = ['kind', 'order_id', 'signal_id', 'date'].includes(field) ? v : ['trading_day', 'suspended'].includes(field) ? v === 'yes' : Number(v);
    }
    return row;
  };
  switch (action) {
    case 'extract': {
      if (value('method') !== 'manual') {
        const startPage = value('start_page');
        const endPage = value('end_page');
        const chunkPages = optionalNumeric('chunk_pages');
        const aiPayload: ExtractAiPayload = {
          ...(startPage && endPage ? { page_range: [Number(startPage), Number(endPage)] } : {}),
          ...(chunkPages !== undefined ? { chunk_pages: Math.min(6, Math.max(1, Math.round(chunkPages))) } : {}),
        };
        return aiPayload;
      }
      const op = value('manual_op') || 'add';
      const targetId = value('target_id');
      if (op === 'delete' && targetId) {
        return {
          items: items.filter(item => item.id !== targetId).map(serializeEvidenceItem),
        };
      }
      const draftItem: Record<string, unknown> = {
        kind: value('kind'),
        page: numeric('page'),
        locator: value('locator'),
        quote: value('quote'),
        rule: value('rule'),
        key: value('key') === 'yes',
      };
      if (value('fields')) {
        const rule: Record<string, unknown> = {
          fields: list('fields'),
          months: numeric('months'),
          end_month: value('end_month'),
          frequency: 'monthly',
          decision: 'month_end_utc',
        };
        if (value('market')) rule.market = value('market');
        const strategy = value('strategy');
        if (strategy) {
          rule.strategy = strategy;
          const strategyParams = collectTemplateParams(strategy);
          if (Object.keys(strategyParams).length > 0) {
            rule.strategy_params = strategyParams;
          }
        }
        draftItem.data_rule = rule;
      }
      if (op === 'edit' && targetId) {
        let replaced = false;
        const nextItems = items.map(item => {
          if (item.id !== targetId) return serializeEvidenceItem(item);
          replaced = true;
          const preserved: Record<string, unknown> = {};
          if (typeof item.inputs === 'string') preserved.inputs = item.inputs;
          if (typeof item.dependencies === 'string') preserved.dependencies = item.dependencies;
          if (typeof item.method === 'string') preserved.method = item.method;
          return { ...preserved, ...draftItem };
        });
        return { items: replaced ? nextItems : [...nextItems, draftItem] };
      }
      return {
        items: [...items.map(serializeEvidenceItem), draftItem],
      };
    }
    case 'verify': return { extract_id, item_id: value('item_id'), decision, reason };
    case 'check_data': return { extract_id, fields: list('fields'), months: numeric('months'), end_month: value('end_month'), target_market: value('target_market') || undefined, sample_case: value('sample_case') || undefined };
    case 'assign_review': return { reviewer_id: value('reviewer_id'), expires_at: date() };
    case 'reproduce': {
      const variant = value('variant');
      const template = value('strategy_template') || 'pb_lf_60_inclusive_full';
      let parameters: Record<string, unknown>;
      if (variant === 'original') {
        parameters = {};
      } else if (variant === 'migration') {
        parameters = { market: value('market') };
      } else if (
        template === 'composite_score_timing' ||
        template === 'sector_rotation_top_k' ||
        template === 'gf_five_dim_dividend' ||
        template === 'technical_indicator_timing'
      ) {
        parameters = collectTemplateParams(template);
      } else {
        const pbThreshold = optionalNumeric('threshold');
        const pbReduction = optionalNumeric('reduction');
        if (pbThreshold !== undefined && pbReduction !== undefined) {
          parameters = { threshold: pbThreshold, reduction: pbReduction };
        } else if (pbReduction !== undefined) {
          parameters = { reduction: pbReduction };
        } else if (pbThreshold !== undefined) {
          parameters = { threshold: pbThreshold };
        } else {
          parameters = { threshold: numeric('threshold') };
        }
      }
      return {
        coverage_id: value('coverage_id'), assignment_id: value('assignment_id'), variant, parameters, sample_use,
        tolerance: { absolute: numeric('absolute'), relative: numeric('relative') }
      };
    }
    case 'compare': return { run_ids: [value('baseline_id'), value('candidate_id')] };
    case 'review': return { run_id: value('run_id'), counterexamples: value('counterexamples').split(/\n/).map(s => s.trim()).filter(Boolean), conclusion: value('conclusion'), sample_use };
    case 'decide': return { review_id: value('review_id'), decision, reason, resume: value('resume') };
    case 'backtest': return {
      decision_id: value('decision_id'), vehicle: {
        symbol: value('symbol'), kind: value('kind'), listed_at: value('listed_at'),
        eligible: value('eligible') === 'yes', lot: numeric('lot'), currency: value('currency')
      },
      account: { id: value('account'), cash: numeric('cash') }, events: data.getAll('row').map(row => trade(`${row}.`)),
    };
    case 'freeze': return {
      backtest_id: value('backtest_id'), account: value('account'), version: value('version'), duration: numeric('duration'),
      required_events: data.getAll('required_events'), limits: { max_order_value: numeric('max_order_value') }
    };
    case 'approve': return { freeze_id: value('freeze_id'), decision, expires_at: date() };
    case 'start': return { approval_id: value('approval_id') };
    case 'event': return { start_id, event_id: value('event_id'), event: trade('') };
    case 'reconcile': return {
      start_id, statement: {
        cash: numeric('cash'), fees: numeric('fees'), settlement: numeric('settlement'),
        positions: value('symbol') ? { [value('symbol')]: numeric('quantity') } : {}, pending: list('pending')
      }
    };
    case 'resume': return { start_id, reconciliation_id: value('reconciliation_id') };
    case 'correct': return { record_id: value('record_id'), changes: { field: value('field'), period: value('period'), value: numeric('value') }, reason };
    case 'improve': return { start_id, baseline_id: value('baseline_id'), candidate_id: value('candidate_id'), review_id: value('review_id'), decision, reason };
    case 'stop': case 'resume_research': return { scope: value('draft_id') ? 'project' : 'global', draft_id: value('draft_id') || undefined, reason };
  }
}
