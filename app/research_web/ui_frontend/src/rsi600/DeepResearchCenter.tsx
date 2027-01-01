import { Suspense, lazy, useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import { Button, RefreshButton, StateView, StatusBanner } from '../components';
import { ShellIcon } from '../icons';
import type { SelectToAskAnchor, SelectToAskTarget } from '../vibe/SelectToAskPopover';
import '../styles/rsi600-deep-research.css';

export type DeepResearchTab = 'macro' | 'industry' | 'company' | 'orders';
export type IndustryTemplateKey = 'consumer' | 'manufacturing' | 'tech' | 'cyclical' | 'financial';
export type InflectionStage = 'early_clue' | 'cross_verified' | 'confirmed' | 'invalidated';
export type ActionGate = 'observe' | 'wait' | 'need_evidence' | 'ready_for_deliberation';

export interface CycleStateDetail {
  cycle: string;
  state: string;
  direction: string;
  score: number | null;
  confidence: string;
  evidence_count: number;
  confirmation_lag_days: number | null;
  reason: string;
}

export interface PolicyStageDetail {
  stage: string;
  status: string;
  evidence: Array<{ summary: string; observed_at?: string | null; source_ref?: string }>;
  counter_evidence: Array<{ summary: string; observed_at?: string | null; source_ref?: string }>;
}

export interface MacroAnalysisResult {
  id?: string;
  region: string;
  as_of: string;
  cycles: Record<string, CycleStateDetail>;
  resonance_count: number;
  divergence_count: number;
  unknown_count: number;
  transition_count: number;
  resonance_direction: string;
  confirmation_lag_days: number;
  investment_clock_phase: string;
  investment_clock_label: string;
  clock_confidence: string;
  clock_reason: string;
  localized_clock_note: string;
  policy_transmission: {
    current_stage: string;
    transmission_blocked: boolean;
    stages: PolicyStageDetail[];
  };
}

export interface IndustryTemplateItem {
  template_key: IndustryTemplateKey;
  label: string;
  core_drivers: string[];
  dimension_guides: Record<string, string>;
  applicability_overrides: Record<string, { applicable: boolean; override_framework: string; reason: string }>;
}

export interface IndustryDossierItem {
  id?: string;
  industry_code: string;
  industry_name: string;
  template_key: IndustryTemplateKey;
  template_label: string;
  as_of: string;
  prosperity_score: number | null;
  prosperity_dimensions: Record<
    string,
    {
      dimension: string;
      applicable: boolean;
      override_note: string;
      score: number | null;
      trend: string;
      evidence: string;
    }
  >;
  financial_overrides: {
    framework: string;
    nim_pct: number | null;
    credit_cost_pct: number | null;
    roe_pct: number | null;
    composite_score: number | null;
    inventory_override_applied: boolean;
  } | null;
  inflection_stage: InflectionStage;
  inflection_stage_label: string;
  inflection_detail: {
    positive_dimensions: string[];
    negative_dimensions: string[];
    verified_source_count: number;
    counter_evidence_count: number;
    rationale: string;
  };
  competitive_landscape: {
    cr3_pct: number | null;
    cr5_pct: number | null;
    leader_share_pct: number | null;
    barriers: string[];
    value_chain_profit_split: {
      upstream_pct: number;
      midstream_pct: number;
      downstream_pct: number;
      total_pct: number;
      sum_is_100: boolean;
    };
    landscape_rating: string;
  };
  summary: string;
}

export interface ThreeStatementYearRow {
  year: number;
  revenue: number;
  gross_profit: number;
  ebit: number;
  net_income: number;
  operating_cashflow: number;
  capex: number;
  fcf: number;
  total_assets: number;
  liabilities_plus_equity: number;
  balance_diff: number;
  balance_check_ok: boolean;
}

export interface ImpliedSolutionRow {
  id: string;
  label: string;
  solved_variable: string;
  solvable: boolean;
  solved_value: number | null;
  model_base_value: number | null;
  gap: number | null;
  unit: string;
  reconstructed_price: number | null;
  residual_error: number;
  verdict: string;
}

export interface CompanyValuationResult {
  id?: string;
  symbol: string;
  company_name: string;
  as_of: string;
  current_price: number;
  balance_check_ok: boolean;
  action_gate: ActionGate;
  three_statement_model: {
    horizon_years: number;
    balance_check_ok: boolean;
    max_balance_diff: number;
    scenarios: Record<
      'bear' | 'base' | 'bull',
      {
        scenario: string;
        revenue_cagr: number;
        avg_fcf_margin: number;
        balance_check_ok: boolean;
        max_balance_diff: number;
        years: ThreeStatementYearRow[];
      }
    >;
    stress_test: {
      min_cash: number;
      cash_runway_ok: boolean;
      survival_verdict: string;
      balance_check_ok: boolean;
    };
  };
  dcf_valuation: {
    per_share_range: { bear: number; base: number; bull: number };
    base: {
      enterprise_value: number;
      cash_and_non_operating_assets: number;
      total_debt: number;
      minority_interest: number;
      equity_value: number;
      diluted_shares: number;
      per_share_value: number;
    };
  };
  relative_valuation: {
    peer_pe_multiple: number;
    peer_ev_ebitda_multiple: number;
    pe_implied_per_share: number | null;
    ev_ebitda_implied_per_share: number | null;
    relative_mid_per_share: number | null;
    divergence_pct: number | null;
    divergence_explanation: string;
  };
  implied_expectations: {
    current_price: number;
    method: string;
    implied_cagr: number | null;
    implied_exit_multiple: number | null;
    conditional_solutions: ImpliedSolutionRow[];
  };
  dual_price_ceiling: {
    base_intrinsic: number;
    required_mos: number;
    margin_of_safety_ceiling: number;
    required_irr: number;
    holding_years: number;
    projected_exit_per_share: number;
    target_return_ceiling: number;
    effective_buy_ceiling: number;
    binding_constraint: string;
    current_price: number;
    upside_to_base_pct: number;
    action_gate: ActionGate;
    action_gate_label: string;
    gate_reason: string;
  };
}

export interface OrderAuditRow {
  contract_id: string;
  parent_contract_id: string | null;
  performance_obligation_id: string;
  customer: string;
  reported_amount: number | null;
  net_delta: number | null;
  stripped_amount: number;
  pending_range?: { min: number; max: number };
  classification: string;
  reason: string;
}

export interface OrderReconcileResult {
  id?: string;
  symbol: string;
  company_name: string;
  as_of: string;
  reported_gross_total: number;
  confirmed_net_total: number;
  duplicate_stripped_total: number;
  cancelled_total: number;
  deferred_total: number;
  pending_verification_range: {
    min: number;
    max: number;
    item_count: number;
    note: string;
  };
  effective_backlog_range: {
    low: number;
    high: number;
  };
  counts_by_classification: Record<string, number>;
  audit_rows: OrderAuditRow[];
}

export interface DeepResearchOverviewResponse {
  owner: string;
  macro: {
    analysis_count: number;
    snapshot_count: number;
    latest: MacroAnalysisResult | null;
    recent: MacroAnalysisResult[];
  };
  industries: {
    dossier_count: number;
    stage_counts: Record<string, number>;
    template_count: number;
    recent: IndustryDossierItem[];
  };
  companies: {
    model_count: number;
    ready_for_deliberation_count: number;
    recent: CompanyValuationResult[];
  };
  orders: {
    audit_count: number;
    confirmed_net_total: number;
    duplicate_stripped_total: number;
    pending_verification_range: { min: number; max: number };
    recent: OrderReconcileResult[];
  };
}

export interface DeepResearchCenterProps {
  accountId?: string;
  defaultSymbol?: string;
  fetchJson?: <T>(path: string, init?: RequestInit) => Promise<T>;
}

export const RSI_DEEP_API_BASE = '/api/research/rsi-deep';

export const DEEP_RESEARCH_TABS: ReadonlyArray<{ id: DeepResearchTab; label: string }> = [
  { id: 'macro', label: '宏观周期与时钟' },
  { id: 'industry', label: '行业景气模板' },
  { id: 'company', label: '个股三表与估值反推' },
  { id: 'orders', label: '订单去重核查' },
];

export const CYCLE_LABELS: Record<string, string> = {
  growth_cycle: '增长周期',
  inventory_cycle: '库存周期',
  credit_cycle: '信用周期',
  liquidity_cycle: '流动性周期',
};

export const POLICY_STAGE_LABELS: Record<string, string> = {
  expectation: '预期阶段',
  text: '政策文本',
  funding: '资金落地',
  real_effect: '实物效果',
};

export const ORDER_CLASS_LABELS: Record<string, string> = {
  new_order: '新增确认',
  supplement_delta: '补充协议净增',
  duplicate_stripped: '重复已剔除',
  cancelled: '已取消扣减',
  deferred: '递延出窗',
  pending_verification: '待核证区间',
};

export const INDUSTRY_TEMPLATE_OPTIONS: ReadonlyArray<{
  key: IndustryTemplateKey;
  label: string;
}> = [
  { key: 'consumer', label: '消费' },
  { key: 'manufacturing', label: '制造' },
  { key: 'tech', label: '科技' },
  { key: 'cyclical', label: '周期' },
  { key: 'financial', label: '金融' },
];

export function buildDeepResearchPath(subpath: string): string {
  const clean = subpath.startsWith('/') ? subpath : `/${subpath}`;
  return `${RSI_DEEP_API_BASE}${clean}`;
}

export function formatMoney(value: number | null | undefined, digits = 2): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  return value.toLocaleString('zh-CN', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

export function formatPct(ratio: number | null | undefined, signed = false): string {
  if (typeof ratio !== 'number' || !Number.isFinite(ratio)) return '--';
  const pct = ratio * 100;
  const sign = signed && pct > 0 ? '+' : '';
  return `${sign}${pct.toFixed(1)}%`;
}

export function formatMultiple(val: number | null | undefined): string {
  if (typeof val !== 'number' || !Number.isFinite(val)) return '--';
  return `${val.toFixed(2)}x`;
}

export function formatActionGateTone(gate: ActionGate | string | undefined): string {
  if (gate === 'ready_for_deliberation') return 'rsi-dr-tone-success';
  if (gate === 'wait') return 'rsi-dr-tone-warning';
  if (gate === 'need_evidence') return 'rsi-dr-tone-danger';
  return 'rsi-dr-tone-muted';
}

export function formatOrderClassTone(cls: string): string {
  if (cls === 'new_order' || cls === 'supplement_delta') return 'rsi-dr-tone-success';
  if (cls === 'duplicate_stripped' || cls === 'cancelled') return 'rsi-dr-tone-danger';
  if (cls === 'pending_verification' || cls === 'deferred') return 'rsi-dr-tone-warning';
  return 'rsi-dr-tone-muted';
}

export function parseNumberField(raw: string, fallback: number): number {
  const parsed = Number(raw);
  return Number.isFinite(parsed) ? parsed : fallback;
}

export interface CompanyModelFormState {
  symbol: string;
  company_name: string;
  current_price: string;
  diluted_shares: string;
  order_backlog: string;
  order_growth_rate: string;
  acceptance_rate: string;
  asp: string;
  gross_margin: string;
  opex_ratio: string;
  ar_days: string;
  inv_days: string;
  ap_days: string;
  wacc: string;
  exit_fcf_multiple: string;
  peer_pe_multiple: string;
  required_mos: string;
  required_irr: string;
  holding_years: string;
}

export function createDefaultCompanyForm(defaultSymbol?: string): CompanyModelFormState {
  return {
    symbol: (defaultSymbol || '300750.SZ').trim().toUpperCase(),
    company_name: defaultSymbol ? '' : '核心装备龙头',
    current_price: '24.50',
    diluted_shares: '100',
    order_backlog: '1200',
    order_growth_rate: '0.14',
    acceptance_rate: '0.86',
    asp: '1.25',
    gross_margin: '0.38',
    opex_ratio: '0.13',
    ar_days: '52',
    inv_days: '60',
    ap_days: '48',
    wacc: '0.095',
    exit_fcf_multiple: '15',
    peer_pe_multiple: '18',
    required_mos: '0.25',
    required_irr: '0.15',
    holding_years: '3',
  };
}

export function validateCompanyModelForm(form: CompanyModelFormState): {
  ok: boolean;
  error?: string;
  payload?: Record<string, unknown>;
} {
  const symbol = form.symbol.trim().toUpperCase();
  if (!symbol) return { ok: false, error: '请输入标的代码（如 300750.SZ）' };
  const currentPrice = Number(form.current_price);
  const dilutedShares = Number(form.diluted_shares);
  const orderBacklog = Number(form.order_backlog);
  const acceptanceRate = Number(form.acceptance_rate);
  const wacc = Number(form.wacc);
  const requiredMos = Number(form.required_mos);
  const requiredIrr = Number(form.required_irr);
  const holdingYears = Number(form.holding_years);

  if (!Number.isFinite(currentPrice) || currentPrice <= 0) {
    return { ok: false, error: '当前股价必须为正数' };
  }
  if (!Number.isFinite(dilutedShares) || dilutedShares <= 0) {
    return { ok: false, error: '稀释股本必须为正数' };
  }
  if (!Number.isFinite(orderBacklog) || orderBacklog <= 0) {
    return { ok: false, error: '在手订单必须为正数' };
  }
  if (!Number.isFinite(acceptanceRate) || acceptanceRate <= 0 || acceptanceRate > 1) {
    return { ok: false, error: '验收率必须在 (0, 1] 之间' };
  }
  if (!Number.isFinite(wacc) || wacc <= 0.01 || wacc >= 0.5) {
    return { ok: false, error: 'WACC 必须在 0.01 到 0.50 之间' };
  }
  if (!Number.isFinite(requiredMos) || requiredMos < 0 || requiredMos >= 0.85) {
    return { ok: false, error: '安全边际折扣必须在 [0, 0.85) 之间' };
  }
  if (!Number.isFinite(requiredIrr) || requiredIrr <= 0 || requiredIrr >= 1) {
    return { ok: false, error: '目标年化回报 IRR 必须在 (0, 1) 之间' };
  }
  if (!Number.isInteger(holdingYears) || holdingYears < 1 || holdingYears > 15) {
    return { ok: false, error: '持有期必须为 1 至 15 的整数' };
  }

  return {
    ok: true,
    payload: {
      symbol,
      company_name: form.company_name.trim() || symbol,
      current_price: currentPrice,
      diluted_shares: dilutedShares,
      order_backlog: orderBacklog,
      order_growth_rate: parseNumberField(form.order_growth_rate, 0.14),
      acceptance_rate: acceptanceRate,
      asp: parseNumberField(form.asp, 1.25),
      gross_margin: parseNumberField(form.gross_margin, 0.38),
      opex_ratio: parseNumberField(form.opex_ratio, 0.13),
      ar_days: parseNumberField(form.ar_days, 52),
      inv_days: parseNumberField(form.inv_days, 60),
      ap_days: parseNumberField(form.ap_days, 48),
      wacc,
      exit_fcf_multiple: parseNumberField(form.exit_fcf_multiple, 15),
      peer_pe_multiple: parseNumberField(form.peer_pe_multiple, 18),
      required_mos: requiredMos,
      required_irr: requiredIrr,
      holding_years: holdingYears,
    },
  };
}

export const SAMPLE_ORDERS_JSON = JSON.stringify(
  [
    {
      contract_id: 'C-2026-001',
      performance_obligation_id: 'OBL-LINE-A',
      customer: '华东新能源集团',
      amount: 320,
      signed_date: '2026-03-10',
      event_type: 'new',
      evidence_status: 'verified',
      note: '主框架设备采购合同',
    },
    {
      contract_id: 'C-2026-001-SUP1',
      parent_contract_id: 'C-2026-001',
      performance_obligation_id: 'OBL-LINE-A',
      customer: '华东新能源集团',
      amount: 410,
      signed_date: '2026-06-18',
      event_type: 'supplement',
      has_independent_payment_terms: false,
      evidence_status: 'verified',
      note: '同履约义务补充协议：总价由320增至410，仅计90净增量',
    },
    {
      contract_id: 'C-2026-001-DUP',
      parent_contract_id: 'C-2026-001',
      performance_obligation_id: 'OBL-LINE-A',
      customer: '华东新能源集团',
      amount: 410,
      signed_date: '2026-06-20',
      event_type: 'supplement',
      has_independent_payment_terms: false,
      evidence_status: 'verified',
      note: '公告重复披露的同金额口径',
    },
    {
      contract_id: 'C-2026-002',
      performance_obligation_id: 'OBL-EXPORT-B',
      customer: '海外储能客户',
      amount: 150,
      signed_date: '2026-08-05',
      event_type: 'new',
      evidence_status: 'missing',
      evidence_min_amount: 60,
      evidence_max_amount: 150,
      note: '缺少预付款凭证，保留在待核证区间而非归零',
    },
  ],
  null,
  2,
);

async function defaultFetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    credentials: 'same-origin',
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers ?? {}),
    },
  });
  const text = await res.text();
  const data = text ? JSON.parse(text) : {};
  if (!res.ok) {
    const detail =
      typeof data?.detail === 'string'
        ? data.detail
        : typeof data?.message === 'string'
          ? data.message
          : `请求失败 (${res.status})`;
    throw new Error(detail);
  }
  return data as T;
}

export function DeepResearchCenter({
  defaultSymbol,
  fetchJson = defaultFetchJson,
}: DeepResearchCenterProps) {
  const [activeTab, setActiveTab] = useState<DeepResearchTab>('company');
  const [loading, setLoading] = useState<boolean>(true);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState<boolean>(false);

  const [overview, setOverview] = useState<DeepResearchOverviewResponse | null>(null);
  const [templates, setTemplates] = useState<IndustryTemplateItem[]>([]);
  const [dossiers, setDossiers] = useState<IndustryDossierItem[]>([]);
  const [macroResult, setMacroResult] = useState<MacroAnalysisResult | null>(null);
  const [companyResult, setCompanyResult] = useState<CompanyValuationResult | null>(null);
  const [orderResult, setOrderResult] = useState<OrderReconcileResult | null>(null);

  // Macro form state
  const [macroRegion, setMacroRegion] = useState<'CN' | 'US'>('CN');
  const [pmiValue, setPmiValue] = useState('50.8');
  const [pmiPrior, setPmiPrior] = useState('49.9');
  const [invDelta, setInvDelta] = useState('0.6');
  const [creditDelta, setCreditDelta] = useState('1.1');
  const [dr007Value, setDr007Value] = useState('1.72');
  const [dr007Prior, setDr007Prior] = useState('1.95');
  const [cpiDelta, setCpiDelta] = useState('-0.2');
  const [policyStageNote, setPolicyStageNote] = useState('财政化债资金已下拨至省级专户');
  const [policyCounterNote, setPolicyCounterNote] = useState('');

  // Industry form state
  const [indCode, setIndCode] = useState('IND-PV-STORAGE');
  const [indName, setIndName] = useState('储能与电力设备');
  const [indTemplate, setIndTemplate] = useState<IndustryTemplateKey>('manufacturing');
  const [indDemandScore, setIndDemandScore] = useState('1.2');
  const [indSupplyScore, setIndSupplyScore] = useState('0.6');
  const [indPriceScore, setIndPriceScore] = useState('0.4');
  const [indEarningsScore, setIndEarningsScore] = useState('0.9');
  const [indCr3, setIndCr3] = useState('64');
  const [indSources, setIndSources] = useState('中标公告台账, 逆变器出口海关数据');
  const [finNim, setFinNim] = useState('1.85');
  const [finCreditCost, setFinCreditCost] = useState('0.72');
  const [finRoe, setFinRoe] = useState('11.8');

  // Company 3-statement & valuation form state
  const [companyForm, setCompanyForm] = useState<CompanyModelFormState>(() =>
    createDefaultCompanyForm(defaultSymbol),
  );
  const [s2aTarget, setS2aTarget] = useState<SelectToAskTarget | null>(null);
  const [s2aAnchor, setS2aAnchor] = useState<SelectToAskAnchor | null>(null);

  const handlePrefillCompanyFromLive = useCallback((inputs: Record<string, unknown>) => {
    setCompanyForm((prev) => {
      const next = { ...prev };
      const strField = (k: string) =>
        typeof inputs[k] === 'string' && String(inputs[k]).trim() ? String(inputs[k]).trim() : null;
      const numField = (k: string) =>
        typeof inputs[k] === 'number' && Number.isFinite(inputs[k] as number)
          ? String(inputs[k])
          : null;
      const sym = strField('symbol');
      if (sym) next.symbol = sym;
      const name = strField('company_name');
      if (name) next.company_name = name;
      const price = numField('current_price');
      if (price) next.current_price = price;
      const shares = numField('diluted_shares');
      if (shares) next.diluted_shares = shares;
      const margin = numField('gross_margin');
      if (margin) next.gross_margin = margin;
      const backlog = numField('order_backlog');
      if (backlog) next.order_backlog = backlog;
      return next;
    });
  }, []);

  // Order reconciliation form state
  const [orderSymbol, setOrderSymbol] = useState((defaultSymbol || '300750.SZ').toUpperCase());
  const [orderCompanyName, setOrderCompanyName] = useState('核心装备龙头');
  const [ordersText, setOrdersText] = useState(SAMPLE_ORDERS_JSON);

  const loadWorkspace = useCallback(
    async (silent = false) => {
      if (silent) {
        setRefreshing(true);
      } else {
        setLoading(true);
      }
      setErrorMessage(null);
      try {
        const [ov, indResp] = await Promise.all([
          fetchJson<DeepResearchOverviewResponse>(buildDeepResearchPath('/overview')),
          fetchJson<{ templates: IndustryTemplateItem[]; dossiers: IndustryDossierItem[] }>(
            buildDeepResearchPath('/industries'),
          ),
        ]);
        setOverview(ov);
        setTemplates(indResp.templates ?? []);
        setDossiers(indResp.dossiers ?? []);
        if (ov.macro.latest) setMacroResult(ov.macro.latest);
        if (ov.companies.recent.length > 0) setCompanyResult(ov.companies.recent[0]);
        if (ov.orders.recent.length > 0) setOrderResult(ov.orders.recent[0]);
      } catch (err) {
        setErrorMessage(err instanceof Error ? err.message : '加载深度研究中心失败');
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [fetchJson],
  );

  useEffect(() => {
    void loadWorkspace(false);
  }, [loadWorkspace]);

  const activeTemplateMeta = useMemo(
    () => templates.find((tpl) => tpl.template_key === indTemplate) ?? null,
    [templates, indTemplate],
  );

  const handleAnalyzeMacro = useCallback(
    async (event: FormEvent) => {
      event.preventDefault();
      setSubmitting(true);
      setErrorMessage(null);
      try {
        const policyEvents: Array<Record<string, unknown>> = [
          { stage: 'expectation', summary: '高层会议释放稳增长信号', is_counter_evidence: false },
          { stage: 'text', summary: '部委印发配套实施方案', is_counter_evidence: false },
        ];
        if (policyStageNote.trim()) {
          policyEvents.push({
            stage: 'funding',
            summary: policyStageNote.trim(),
            is_counter_evidence: false,
          });
        }
        if (policyCounterNote.trim()) {
          policyEvents.push({
            stage: 'real_effect',
            summary: policyCounterNote.trim(),
            is_counter_evidence: true,
          });
        }
        const res = await fetchJson<MacroAnalysisResult>(buildDeepResearchPath('/macro/analyze'), {
          method: 'POST',
          body: JSON.stringify({
            region: macroRegion,
            indicators: [
              {
                indicator_code: 'pmi',
                indicator_name: '制造业PMI',
                cycle_bucket: 'growth',
                value: parseNumberField(pmiValue, 50.5),
                prior_value: parseNumberField(pmiPrior, 49.9),
                effective_at: '2026-11-30',
                published_at: '2026-12-01',
                revision_tag: 'final',
              },
              {
                indicator_code: 'finished_goods_inv',
                indicator_name: '工业产成品库存同比变化',
                cycle_bucket: 'inventory',
                yoy_delta: parseNumberField(invDelta, 0.5),
                effective_at: '2026-11-30',
                published_at: '2026-12-15',
                revision_tag: 'preliminary',
              },
              {
                indicator_code: 'credit_impulse',
                indicator_name: '社融/信用脉冲',
                cycle_bucket: 'credit',
                momentum: parseNumberField(creditDelta, 0.8),
                effective_at: '2026-11-30',
                published_at: '2026-12-12',
                revision_tag: 'preliminary',
              },
              {
                indicator_code: 'dr007',
                indicator_name: '资金利率DR007',
                cycle_bucket: 'liquidity',
                value: parseNumberField(dr007Value, 1.75),
                prior_value: parseNumberField(dr007Prior, 1.95),
                effective_at: '2026-12-10',
                published_at: '2026-12-11',
                revision_tag: 'final',
              },
              {
                indicator_code: 'cpi',
                indicator_name: '核心通胀变动',
                cycle_bucket: 'inflation',
                yoy_delta: parseNumberField(cpiDelta, -0.2),
                effective_at: '2026-11-30',
                published_at: '2026-12-09',
                revision_tag: 'final',
              },
            ],
            policy_events: policyEvents,
          }),
        });
        setMacroResult(res);
        void loadWorkspace(true);
      } catch (err) {
        setErrorMessage(err instanceof Error ? err.message : '宏观周期分析失败');
      } finally {
        setSubmitting(false);
      }
    },
    [
      cpiDelta,
      creditDelta,
      dr007Prior,
      dr007Value,
      fetchJson,
      invDelta,
      loadWorkspace,
      macroRegion,
      pmiPrior,
      pmiValue,
      policyCounterNote,
      policyStageNote,
    ],
  );

  const handleSaveIndustry = useCallback(
    async (event: FormEvent) => {
      event.preventDefault();
      setSubmitting(true);
      setErrorMessage(null);
      try {
        const sources = indSources
          .split(/[,，]/)
          .map((item) => item.trim())
          .filter(Boolean);
        const body: Record<string, unknown> = {
          industry_code: indCode.trim() || 'IND-CUSTOM',
          industry_name: indName.trim() || '未命名行业',
          template_key: indTemplate,
          prosperity_dimensions: {
            demand: { score: parseNumberField(indDemandScore, 0.8), trend: 'up', evidence: '需求高频验证' },
            supply: { score: parseNumberField(indSupplyScore, 0.4), trend: 'flat', evidence: '产能增速趋缓' },
            inventory: { score: 0.3, trend: 'up', evidence: '渠道库存健康' },
            price: { score: parseNumberField(indPriceScore, 0.4), trend: 'up', evidence: '招标均价企稳' },
            unit_economics: { score: 0.6, trend: 'up', evidence: '单机毛利修复' },
            earnings: { score: parseNumberField(indEarningsScore, 0.8), trend: 'up', evidence: '业绩预告上修' },
          },
          competitive_landscape: {
            cr3_pct: parseNumberField(indCr3, 60),
            barriers: ['规模制造壁垒', '客户认证周期'],
            value_chain_profit_split: {
              upstream_pct: 25,
              midstream_pct: 45,
              downstream_pct: 30,
            },
          },
          evidence_sources: sources,
          summary: `${indName.trim()} 六维景气与拐点核查记录`,
        };
        if (indTemplate === 'financial') {
          body.financial_overrides = {
            nim_pct: parseNumberField(finNim, 1.85),
            credit_cost_pct: parseNumberField(finCreditCost, 0.72),
            roe_pct: parseNumberField(finRoe, 11.8),
          };
        }
        await fetchJson<IndustryDossierItem>(buildDeepResearchPath('/industries/dossier'), {
          method: 'POST',
          body: JSON.stringify(body),
        });
        await loadWorkspace(true);
      } catch (err) {
        setErrorMessage(err instanceof Error ? err.message : '保存行业景气档案失败');
      } finally {
        setSubmitting(false);
      }
    },
    [
      fetchJson,
      finCreditCost,
      finNim,
      finRoe,
      indCode,
      indCr3,
      indDemandScore,
      indEarningsScore,
      indName,
      indPriceScore,
      indSources,
      indSupplyScore,
      indTemplate,
      loadWorkspace,
    ],
  );

  const handleRunCompanyModel = useCallback(
    async (event: FormEvent) => {
      event.preventDefault();
      const validation = validateCompanyModelForm(companyForm);
      if (!validation.ok || !validation.payload) {
        setErrorMessage(validation.error || '请检查模型参数');
        return;
      }
      setSubmitting(true);
      setErrorMessage(null);
      try {
        const res = await fetchJson<CompanyValuationResult>(
          buildDeepResearchPath('/companies/model'),
          {
            method: 'POST',
            body: JSON.stringify(validation.payload),
          },
        );
        setCompanyResult(res);
        void loadWorkspace(true);
      } catch (err) {
        setErrorMessage(err instanceof Error ? err.message : '三表与估值计算失败');
      } finally {
        setSubmitting(false);
      }
    },
    [companyForm, fetchJson, loadWorkspace],
  );

  const handleReconcileOrders = useCallback(
    async (event: FormEvent) => {
      event.preventDefault();
      setSubmitting(true);
      setErrorMessage(null);
      try {
        const parsed = JSON.parse(ordersText);
        if (!Array.isArray(parsed) || parsed.length === 0) {
          throw new Error('订单列表必须是非空 JSON 数组');
        }
        const res = await fetchJson<OrderReconcileResult>(
          buildDeepResearchPath('/companies/orders/reconcile'),
          {
            method: 'POST',
            body: JSON.stringify({
              symbol: orderSymbol.trim().toUpperCase() || '300750.SZ',
              company_name: orderCompanyName.trim() || orderSymbol.trim().toUpperCase(),
              orders: parsed,
            }),
          },
        );
        setOrderResult(res);
        void loadWorkspace(true);
      } catch (err) {
        setErrorMessage(err instanceof Error ? err.message : '订单去重核查失败');
      } finally {
        setSubmitting(false);
      }
    },
    [fetchJson, loadWorkspace, orderCompanyName, orderSymbol, ordersText],
  );

  const updateCompanyField = useCallback(
    (field: keyof CompanyModelFormState, value: string) => {
      setCompanyForm((prev) => ({ ...prev, [field]: value }));
    },
    [],
  );

  const latestClockLabel = overview?.macro.latest?.investment_clock_label ?? '待确认';
  const latestResonance = overview?.macro.latest
    ? `共振 ${overview.macro.latest.resonance_count} / 分化 ${overview.macro.latest.divergence_count}`
    : '尚无 PIT 快照';

  return (
    <section className="rsi-dr-workspace" aria-label="宏观行业个股深度研究中心">
      <header className="rsi-dr-header">
        <div className="rsi-dr-title-group">
          <h2 className="rsi-dr-title">宏观 · 行业 · 个股深度研究中心</h2>
          <p className="rsi-dr-subtitle">
            四周期时钟识别、五类行业景气模板、三表联动估值反推、双买价上限与订单去重核查
          </p>
        </div>
        <div className="rsi-dr-header-actions">
          <RefreshButton loading={refreshing} onClick={() => void loadWorkspace(true)} />
        </div>
      </header>

      {errorMessage ? (
        <StatusBanner tone="danger" onDismiss={() => setErrorMessage(null)}>
          {errorMessage}
        </StatusBanner>
      ) : null}

      {/* 4-KPI Horizontal Strip (Borderless, Zero Vertical Dividers, Tabular-Nums) */}
      <div className="rsi-dr-kpi-strip" role="region" aria-label="核心深度研究指标">
        <div className="rsi-dr-kpi-item">
          <span className="rsi-dr-kpi-label">宏观周期</span>
          <span className="rsi-dr-kpi-value">{latestClockLabel}</span>
          <span className="rsi-dr-kpi-meta">{latestResonance}</span>
        </div>
        <div className="rsi-dr-kpi-item">
          <span className="rsi-dr-kpi-label">行业档案</span>
          <span className="rsi-dr-kpi-value">{overview?.industries.dossier_count ?? 0}</span>
          <span className="rsi-dr-kpi-meta">
            趋势确认 {overview?.industries.stage_counts?.confirmed ?? 0} · 5 类标准模板
          </span>
        </div>
        <div className="rsi-dr-kpi-item">
          <span className="rsi-dr-kpi-label">个股模型</span>
          <span className="rsi-dr-kpi-value">{overview?.companies.model_count ?? 0}</span>
          <span className="rsi-dr-kpi-meta">
            可进入审议 {overview?.companies.ready_for_deliberation_count ?? 0}
          </span>
        </div>
        <div className="rsi-dr-kpi-item">
          <span className="rsi-dr-kpi-label">核查订单净额</span>
          <span className="rsi-dr-kpi-value">
            {formatMoney(overview?.orders.confirmed_net_total ?? 0, 1)}
          </span>
          <span className="rsi-dr-kpi-meta">
            剔除重复 {formatMoney(overview?.orders.duplicate_stripped_total ?? 0, 1)}
          </span>
        </div>
      </div>

      {/* Pure-Text T2 Underline Tabs */}
      <div className="rsi-dr-tabs" role="tablist" aria-label="深度研究工作区页签">
        {DEEP_RESEARCH_TABS.map((tab) => (
          <button
            key={tab.id}
            type="button"
            role="tab"
            className="rsi-dr-tab"
            aria-selected={activeTab === tab.id}
            onClick={() => setActiveTab(tab.id)}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {loading && !overview ? (
        <StateView variant="loading" layout="table" title="正在加载深度研究中心" />
      ) : null}

      {/* Tab 1: 宏观周期与时钟 */}
      {!loading && activeTab === 'macro' ? (
        <div className="rsi-dr-section" role="tabpanel" aria-label="宏观周期与时钟">
          <div className="rsi-dr-block">
            <div className="rsi-dr-block-head">
              <h3 className="rsi-dr-block-title">PIT 宏观指标与四周期识别</h3>
              <p className="rsi-dr-block-note">
                独立识别增长/库存/信用/流动性四周期，指标缺失或分化时显式输出 unknown / transition
              </p>
            </div>
            <form className="rsi-dr-form" onSubmit={handleAnalyzeMacro}>
              <div className="rsi-dr-form-grid">
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">经济体</span>
                  <select
                    className="rsi-dr-select"
                    value={macroRegion}
                    onChange={(e) => setMacroRegion(e.target.value as 'CN' | 'US')}
                  >
                    <option value="CN">中国 (CN)</option>
                    <option value="US">美国 (US)</option>
                  </select>
                </label>
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">PMI 现值</span>
                  <input
                    className="rsi-dr-input is-num"
                    value={pmiValue}
                    onChange={(e) => setPmiValue(e.target.value)}
                  />
                </label>
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">PMI 前值</span>
                  <input
                    className="rsi-dr-input is-num"
                    value={pmiPrior}
                    onChange={(e) => setPmiPrior(e.target.value)}
                  />
                </label>
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">库存同比变化</span>
                  <input
                    className="rsi-dr-input is-num"
                    value={invDelta}
                    onChange={(e) => setInvDelta(e.target.value)}
                  />
                </label>
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">信用脉冲动量</span>
                  <input
                    className="rsi-dr-input is-num"
                    value={creditDelta}
                    onChange={(e) => setCreditDelta(e.target.value)}
                  />
                </label>
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">资金利率 DR007</span>
                  <input
                    className="rsi-dr-input is-num"
                    value={dr007Value}
                    onChange={(e) => setDr007Value(e.target.value)}
                  />
                </label>
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">DR007 前值</span>
                  <input
                    className="rsi-dr-input is-num"
                    value={dr007Prior}
                    onChange={(e) => setDr007Prior(e.target.value)}
                  />
                </label>
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">通胀同比变动</span>
                  <input
                    className="rsi-dr-input is-num"
                    value={cpiDelta}
                    onChange={(e) => setCpiDelta(e.target.value)}
                  />
                </label>
              </div>
              <div className="rsi-dr-form-grid">
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">资金落地证据 (funding)</span>
                  <input
                    className="rsi-dr-input"
                    value={policyStageNote}
                    onChange={(e) => setPolicyStageNote(e.target.value)}
                  />
                </label>
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">实物效果反证 (可选 counter-evidence)</span>
                  <input
                    className="rsi-dr-input"
                    value={policyCounterNote}
                    placeholder="如：终端开工率连续两月低于预期"
                    onChange={(e) => setPolicyCounterNote(e.target.value)}
                  />
                </label>
              </div>
              <div className="rsi-dr-form-foot">
                <span className="rsi-dr-block-note">结果将以 PIT 快照落盘至个人 SQLite</span>
                <Button type="submit" variant="primary" pending={submitting}>
                  运行周期识别
                </Button>
              </div>
            </form>
          </div>

          {macroResult ? (
            <>
              <div className="rsi-dr-block">
                <div className="rsi-dr-block-head">
                  <h3 className="rsi-dr-block-title">
                    本土化投资时钟：{macroResult.investment_clock_label}（{macroResult.investment_clock_phase}）
                  </h3>
                  <span className="rsi-dr-block-note rsi-dr-num">
                    共振 {macroResult.resonance_count} · 分化 {macroResult.divergence_count} · 平均发布滞后{' '}
                    {macroResult.confirmation_lag_days} 天
                  </span>
                </div>
                <p className="rsi-dr-block-note">{macroResult.clock_reason}</p>
                <div className="rsi-dr-quad-grid">
                  {Object.entries(macroResult.cycles).map(([key, item]) => (
                    <div key={key} className="rsi-dr-metric-cell">
                      <div className="rsi-dr-metric-head">
                        <span className="rsi-dr-metric-name">{CYCLE_LABELS[key] ?? key}</span>
                        <span className="rsi-dr-tag-text rsi-dr-tone-muted">{item.confidence}</span>
                      </div>
                      <span className="rsi-dr-metric-primary">{item.state}</span>
                      <span className="rsi-dr-metric-sub">{item.reason}</span>
                    </div>
                  ))}
                </div>
              </div>

              <div className="rsi-dr-block">
                <div className="rsi-dr-block-head">
                  <h3 className="rsi-dr-block-title">政策传导四阶段追踪</h3>
                  <span
                    className={`rsi-dr-tag-text ${
                      macroResult.policy_transmission.transmission_blocked
                        ? 'rsi-dr-tone-danger'
                        : 'rsi-dr-tone-success'
                    }`}
                  >
                    当前阶段：{POLICY_STAGE_LABELS[macroResult.policy_transmission.current_stage] ?? macroResult.policy_transmission.current_stage}
                  </span>
                </div>
                <div className="rsi-dr-quad-grid">
                  {macroResult.policy_transmission.stages.map((st) => (
                    <div key={st.stage} className="rsi-dr-metric-cell">
                      <div className="rsi-dr-metric-head">
                        <span className="rsi-dr-metric-name">
                          {POLICY_STAGE_LABELS[st.stage] ?? st.stage}
                        </span>
                        <span className="rsi-dr-tag-text rsi-dr-tone-muted">{st.status}</span>
                      </div>
                      <span className="rsi-dr-metric-sub">
                        正面证据 {st.evidence.length} 条 · 反证 {st.counter_evidence.length} 条
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </>
          ) : null}
        </div>
      ) : null}

      {/* Tab 2: 行业景气模板 */}
      {!loading && activeTab === 'industry' ? (
        <div className="rsi-dr-section" role="tabpanel" aria-label="行业景气模板">
          <div className="rsi-dr-block">
            <div className="rsi-dr-block-head">
              <h3 className="rsi-dr-block-title">五类行业景气模板与拐点定级</h3>
              <p className="rsi-dr-block-note">
                金融模板自动覆盖实物库存维度，切换为 NIM / 信用成本 / ROE 专项口径
              </p>
            </div>
            <form className="rsi-dr-form" onSubmit={handleSaveIndustry}>
              <div className="rsi-dr-form-grid">
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">行业模板</span>
                  <select
                    className="rsi-dr-select"
                    value={indTemplate}
                    onChange={(e) => setIndTemplate(e.target.value as IndustryTemplateKey)}
                  >
                    {INDUSTRY_TEMPLATE_OPTIONS.map((opt) => (
                      <option key={opt.key} value={opt.key}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">行业编码</span>
                  <input
                    className="rsi-dr-input"
                    value={indCode}
                    onChange={(e) => setIndCode(e.target.value)}
                  />
                </label>
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">行业名称</span>
                  <input
                    className="rsi-dr-input"
                    value={indName}
                    onChange={(e) => setIndName(e.target.value)}
                  />
                </label>
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">需求景气 (-2~+2)</span>
                  <input
                    className="rsi-dr-input is-num"
                    value={indDemandScore}
                    onChange={(e) => setIndDemandScore(e.target.value)}
                  />
                </label>
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">供给约束 (-2~+2)</span>
                  <input
                    className="rsi-dr-input is-num"
                    value={indSupplyScore}
                    onChange={(e) => setIndSupplyScore(e.target.value)}
                  />
                </label>
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">价格景气 (-2~+2)</span>
                  <input
                    className="rsi-dr-input is-num"
                    value={indPriceScore}
                    onChange={(e) => setIndPriceScore(e.target.value)}
                  />
                </label>
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">盈利兑现 (-2~+2)</span>
                  <input
                    className="rsi-dr-input is-num"
                    value={indEarningsScore}
                    onChange={(e) => setIndEarningsScore(e.target.value)}
                  />
                </label>
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">CR3 集中度 (%)</span>
                  <input
                    className="rsi-dr-input is-num"
                    value={indCr3}
                    onChange={(e) => setIndCr3(e.target.value)}
                  />
                </label>
              </div>
              {indTemplate === 'financial' ? (
                <div className="rsi-dr-form-grid">
                  <label className="rsi-dr-field">
                    <span className="rsi-dr-label">净息差 NIM (%)</span>
                    <input
                      className="rsi-dr-input is-num"
                      value={finNim}
                      onChange={(e) => setFinNim(e.target.value)}
                    />
                  </label>
                  <label className="rsi-dr-field">
                    <span className="rsi-dr-label">信用成本 (%)</span>
                    <input
                      className="rsi-dr-input is-num"
                      value={finCreditCost}
                      onChange={(e) => setFinCreditCost(e.target.value)}
                    />
                  </label>
                  <label className="rsi-dr-field">
                    <span className="rsi-dr-label">ROE (%)</span>
                    <input
                      className="rsi-dr-input is-num"
                      value={finRoe}
                      onChange={(e) => setFinRoe(e.target.value)}
                    />
                  </label>
                </div>
              ) : null}
              <div className="rsi-dr-form-grid">
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">交叉验证证据源（逗号分隔）</span>
                  <input
                    className="rsi-dr-input"
                    value={indSources}
                    onChange={(e) => setIndSources(e.target.value)}
                  />
                </label>
              </div>
              <div className="rsi-dr-form-foot">
                <span className="rsi-dr-block-note">
                  {activeTemplateMeta
                    ? `模板核心抓手：${activeTemplateMeta.core_drivers.join(' · ')}`
                    : '覆盖需求、供给、库存、价格、单品经济性与盈利六维'}
                </span>
                <Button type="submit" variant="primary" pending={submitting}>
                  保存档案
                </Button>
              </div>
            </form>
          </div>

          <div className="rsi-dr-block">
            <div className="rsi-dr-block-head">
              <h3 className="rsi-dr-block-title">已归档行业景气台账</h3>
              <span className="rsi-dr-block-note rsi-dr-num">共 {dossiers.length} 条</span>
            </div>
            {dossiers.length === 0 ? (
              <p className="rsi-dr-block-note">暂无行业景气档案，请先选择模板并保存。</p>
            ) : (
              <div className="rsi-dr-table-wrap">
                <table className="rsi-dr-table">
                  <thead>
                    <tr>
                      <th>行业</th>
                      <th>模板</th>
                      <th>拐点阶段</th>
                      <th className="is-num">综合景气分</th>
                      <th className="is-num">CR3</th>
                      <th>竞争格局</th>
                      <th>判定依据</th>
                    </tr>
                  </thead>
                  <tbody>
                    {dossiers.map((item) => (
                      <tr key={item.industry_code}>
                        <td>{item.industry_name}</td>
                        <td>{item.template_label}</td>
                        <td>
                          <span className="rsi-dr-tag-text">{item.inflection_stage_label}</span>
                        </td>
                        <td className="is-num">{formatMoney(item.prosperity_score, 2)}</td>
                        <td className="is-num">
                          {item.competitive_landscape.cr3_pct !== null
                            ? `${item.competitive_landscape.cr3_pct}%`
                            : '--'}
                        </td>
                        <td>{item.competitive_landscape.landscape_rating}</td>
                        <td
                          className="rsi-dr-cell-clamp"
                          data-tooltip={item.inflection_detail.rationale}
                        >
                          {item.inflection_detail.rationale}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      ) : null}

      {/* Tab 3: 个股三表与估值反推 */}
      {!loading && activeTab === 'company' ? (
        <div className="rsi-dr-section" role="tabpanel" aria-label="个股三表与估值反推">
          <Suspense fallback={null}>
            <LazyLiveDataBridgeBar
              mode="company"
              symbol={companyForm.symbol}
              onPrefillCompany={handlePrefillCompanyFromLive}
              fetchJson={fetchJson}
            />
          </Suspense>
          <div className="rsi-dr-block">
            <div className="rsi-dr-block-head">
              <h3 className="rsi-dr-block-title">三表联动盈利预测与估值反推运行器</h3>
              <p className="rsi-dr-block-note">
                订单验收驱动收入→毛利→EBIT→营运资金→FCF，自动校验资产=负债+权益并反推市场隐含预期
              </p>
            </div>
            <form className="rsi-dr-form" onSubmit={handleRunCompanyModel}>
              <div className="rsi-dr-form-grid">
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">标的代码</span>
                  <input
                    className="rsi-dr-input"
                    value={companyForm.symbol}
                    onChange={(e) => updateCompanyField('symbol', e.target.value)}
                  />
                </label>
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">公司名称</span>
                  <input
                    className="rsi-dr-input"
                    value={companyForm.company_name}
                    onChange={(e) => updateCompanyField('company_name', e.target.value)}
                  />
                </label>
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">当前股价</span>
                  <input
                    className="rsi-dr-input is-num"
                    value={companyForm.current_price}
                    onChange={(e) => updateCompanyField('current_price', e.target.value)}
                  />
                </label>
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">稀释股本</span>
                  <input
                    className="rsi-dr-input is-num"
                    value={companyForm.diluted_shares}
                    onChange={(e) => updateCompanyField('diluted_shares', e.target.value)}
                  />
                </label>
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">期初在手订单</span>
                  <input
                    className="rsi-dr-input is-num"
                    value={companyForm.order_backlog}
                    onChange={(e) => updateCompanyField('order_backlog', e.target.value)}
                  />
                </label>
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">订单年增速</span>
                  <input
                    className="rsi-dr-input is-num"
                    value={companyForm.order_growth_rate}
                    onChange={(e) => updateCompanyField('order_growth_rate', e.target.value)}
                  />
                </label>
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">验收交付率</span>
                  <input
                    className="rsi-dr-input is-num"
                    value={companyForm.acceptance_rate}
                    onChange={(e) => updateCompanyField('acceptance_rate', e.target.value)}
                  />
                </label>
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">毛利率</span>
                  <input
                    className="rsi-dr-input is-num"
                    value={companyForm.gross_margin}
                    onChange={(e) => updateCompanyField('gross_margin', e.target.value)}
                  />
                </label>
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">WACC</span>
                  <input
                    className="rsi-dr-input is-num"
                    value={companyForm.wacc}
                    onChange={(e) => updateCompanyField('wacc', e.target.value)}
                  />
                </label>
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">退出倍数 EV/FCF</span>
                  <input
                    className="rsi-dr-input is-num"
                    value={companyForm.exit_fcf_multiple}
                    onChange={(e) => updateCompanyField('exit_fcf_multiple', e.target.value)}
                  />
                </label>
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">安全边际折扣</span>
                  <input
                    className="rsi-dr-input is-num"
                    value={companyForm.required_mos}
                    onChange={(e) => updateCompanyField('required_mos', e.target.value)}
                  />
                </label>
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">目标年化 IRR</span>
                  <input
                    className="rsi-dr-input is-num"
                    value={companyForm.required_irr}
                    onChange={(e) => updateCompanyField('required_irr', e.target.value)}
                  />
                </label>
              </div>
              <div className="rsi-dr-form-foot">
                <span className="rsi-dr-block-note">
                  自动冻结 Bear / Base / Bull 三情景及极端压力测试
                </span>
                <Button type="submit" variant="primary" pending={submitting}>
                  运行三表与估值
                </Button>
              </div>
            </form>
          </div>

          {companyResult ? (
            <>
              {/* Bear / Base / Bull + Balance Check + Dual Price Ceiling */}
              <div className="rsi-dr-block">
                <div className="rsi-dr-block-head">
                  <h3 className="rsi-dr-block-title">
                    {companyResult.symbol} · {companyResult.company_name} 估值区间与双买价上限
                  </h3>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    data-s2a-trigger="deep-research-valuation"
                    onClick={(e) => {
                      const rect = e.currentTarget.getBoundingClientRect();
                      setS2aAnchor({ top: rect.bottom + 6, left: rect.left });
                      setS2aTarget({
                        sourceModule: 'deep_research',
                        selectionKind: 'metric_cell',
                        label: `${companyResult.symbol} ${companyResult.company_name} 三表估值区间`,
                        symbol: companyResult.symbol,
                        asOf: companyResult.as_of,
                        metrics: {
                          现价: companyResult.current_price,
                          基准内在价值: companyResult.dcf_valuation.per_share_range.base,
                          最终买价上限: companyResult.dual_price_ceiling.effective_buy_ceiling,
                          相对基准空间: `${(companyResult.dual_price_ceiling.upside_to_base_pct * 100).toFixed(1)}%`,
                          决策门禁: companyResult.dual_price_ceiling.action_gate_label,
                        },
                      });
                    }}
                  >
                    <ShellIcon name="spark" />
                    <span>划选即问</span>
                  </Button>
                  <span
                    className={`rsi-dr-tag-text ${
                      companyResult.balance_check_ok ? 'rsi-dr-tone-success' : 'rsi-dr-tone-danger'
                    }`}
                  >
                    <ShellIcon
                      name={companyResult.balance_check_ok ? 'checkCircle' : 'warning'}
                      className="rsi-dr-inline-icon"
                    />{' '}
                    {companyResult.balance_check_ok ? '资产=负债+权益 核平' : '三表未核平'}
                  </span>
                </div>

                <div className="rsi-dr-quad-grid">
                  <div className="rsi-dr-metric-cell">
                    <span className="rsi-dr-metric-name">悲观 / 基准 / 乐观 每股内在价值</span>
                    <span className="rsi-dr-metric-primary">
                      {formatMoney(companyResult.dcf_valuation.per_share_range.bear)} /{' '}
                      {formatMoney(companyResult.dcf_valuation.per_share_range.base)} /{' '}
                      {formatMoney(companyResult.dcf_valuation.per_share_range.bull)}
                    </span>
                    <span className="rsi-dr-metric-sub">
                      现价 {formatMoney(companyResult.current_price)} · 相对基准空间{' '}
                      {formatPct(companyResult.dual_price_ceiling.upside_to_base_pct, true)}
                    </span>
                  </div>

                  <div className="rsi-dr-metric-cell">
                    <span className="rsi-dr-metric-name">安全边际上限</span>
                    <span className="rsi-dr-metric-primary">
                      {formatMoney(companyResult.dual_price_ceiling.margin_of_safety_ceiling)}
                    </span>
                    <span className="rsi-dr-metric-sub">
                      基准价值 × (1 - {formatPct(companyResult.dual_price_ceiling.required_mos)})
                    </span>
                  </div>

                  <div className="rsi-dr-metric-cell">
                    <span className="rsi-dr-metric-name">持有期回报上限</span>
                    <span className="rsi-dr-metric-primary">
                      {formatMoney(companyResult.dual_price_ceiling.target_return_ceiling)}
                    </span>
                    <span className="rsi-dr-metric-sub">
                      {companyResult.dual_price_ceiling.holding_years} 年目标 IRR{' '}
                      {formatPct(companyResult.dual_price_ceiling.required_irr)}
                    </span>
                  </div>

                  <div className="rsi-dr-metric-cell">
                    <div className="rsi-dr-metric-head">
                      <span className="rsi-dr-metric-name">最终买价上限</span>
                      <span
                        className={`rsi-dr-tag-text ${formatActionGateTone(
                          companyResult.dual_price_ceiling.action_gate,
                        )}`}
                      >
                        {companyResult.dual_price_ceiling.action_gate_label}
                      </span>
                    </div>
                    <span className="rsi-dr-metric-primary">
                      {formatMoney(companyResult.dual_price_ceiling.effective_buy_ceiling)}
                    </span>
                    <span className="rsi-dr-metric-sub">
                      {companyResult.dual_price_ceiling.gate_reason}
                    </span>
                  </div>
                </div>

                <p className="rsi-dr-block-note">
                  相对估值交叉验证（PE {formatMoney(companyResult.relative_valuation.pe_implied_per_share)} / EV-EBITDA{' '}
                  {formatMoney(companyResult.relative_valuation.ev_ebitda_implied_per_share)}）：
                  {companyResult.relative_valuation.divergence_explanation}
                </p>
                <p className="rsi-dr-block-note">
                  极端压力测试：{companyResult.three_statement_model.stress_test.survival_verdict}（最低期末现金{' '}
                  <span className="rsi-dr-num">
                    {formatMoney(companyResult.three_statement_model.stress_test.min_cash)}
                  </span>
                  ）
                </p>
              </div>

              {/* Market-Implied Expectations Reverse-Solver */}
              <div className="rsi-dr-block">
                <div className="rsi-dr-block-head">
                  <h3 className="rsi-dr-block-title">市场隐含预期反推（条件多解）</h3>
                  <span className="rsi-dr-block-note">
                    基于现价 {formatMoney(companyResult.implied_expectations.current_price)} 确定性二分求解
                  </span>
                </div>
                <div className="rsi-dr-table-wrap">
                  <table className="rsi-dr-table">
                    <thead>
                      <tr>
                        <th>条件反推维度</th>
                        <th className="is-num">市场隐含值</th>
                        <th className="is-num">模型基准值</th>
                        <th className="is-num">还原股价</th>
                        <th>预期差结论</th>
                      </tr>
                    </thead>
                    <tbody>
                      {companyResult.implied_expectations.conditional_solutions.map((sol) => (
                        <tr key={sol.id}>
                          <td>{sol.label}</td>
                          <td className="is-num">
                            {sol.unit === 'ratio'
                              ? formatPct(sol.solved_value, true)
                              : formatMultiple(sol.solved_value)}
                          </td>
                          <td className="is-num">
                            {sol.unit === 'ratio'
                              ? formatPct(sol.model_base_value, true)
                              : formatMultiple(sol.model_base_value)}
                          </td>
                          <td className="is-num">{formatMoney(sol.reconstructed_price)}</td>
                          <td className="rsi-dr-cell-clamp" data-tooltip={sol.verdict}>
                            {sol.verdict}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              {/* Base 3-Statement Table */}
              <div className="rsi-dr-block">
                <div className="rsi-dr-block-head">
                  <h3 className="rsi-dr-block-title">基准情景三表联动明细</h3>
                  <span className="rsi-dr-block-note rsi-dr-num">
                    最大恒等式残差 {companyResult.three_statement_model.max_balance_diff}
                  </span>
                </div>
                <div className="rsi-dr-table-wrap">
                  <table className="rsi-dr-table">
                    <thead>
                      <tr>
                        <th>预测期</th>
                        <th className="is-num">营业收入</th>
                        <th className="is-num">EBIT</th>
                        <th className="is-num">净利润</th>
                        <th className="is-num">经营现金流</th>
                        <th className="is-num">自由现金流</th>
                        <th className="is-num">总资产</th>
                        <th className="is-num">负债+权益</th>
                        <th>配平</th>
                      </tr>
                    </thead>
                    <tbody>
                      {companyResult.three_statement_model.scenarios.base.years.map((row) => (
                        <tr key={row.year}>
                          <td>Year {row.year}</td>
                          <td className="is-num">{formatMoney(row.revenue, 1)}</td>
                          <td className="is-num">{formatMoney(row.ebit, 1)}</td>
                          <td className="is-num">{formatMoney(row.net_income, 1)}</td>
                          <td className="is-num">{formatMoney(row.operating_cashflow, 1)}</td>
                          <td className="is-num">{formatMoney(row.fcf, 1)}</td>
                          <td className="is-num">{formatMoney(row.total_assets, 1)}</td>
                          <td className="is-num">{formatMoney(row.liabilities_plus_equity, 1)}</td>
                          <td
                            className={
                              row.balance_check_ok ? 'rsi-dr-tone-success' : 'rsi-dr-tone-danger'
                            }
                          >
                            {row.balance_check_ok ? '核平' : '失衡'}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          ) : null}
        </div>
      ) : null}

      {/* Tab 4: 订单去重核查 */}
      {!loading && activeTab === 'orders' ? (
        <div className="rsi-dr-section" role="tabpanel" aria-label="订单去重核查">
          <div className="rsi-dr-block">
            <div className="rsi-dr-block-head">
              <h3 className="rsi-dr-block-title">重复订单与补充协议净增量去重核查</h3>
              <p className="rsi-dr-block-note">
                按主合同 + 履约义务 + 独立付款条款逐行核对，剥离重复披露口径，缺失证据保留待核证区间
              </p>
            </div>
            <form className="rsi-dr-form" onSubmit={handleReconcileOrders}>
              <div className="rsi-dr-form-grid">
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">标的代码</span>
                  <input
                    className="rsi-dr-input"
                    value={orderSymbol}
                    onChange={(e) => setOrderSymbol(e.target.value)}
                  />
                </label>
                <label className="rsi-dr-field">
                  <span className="rsi-dr-label">公司名称</span>
                  <input
                    className="rsi-dr-input"
                    value={orderCompanyName}
                    onChange={(e) => setOrderCompanyName(e.target.value)}
                  />
                </label>
              </div>
              <label className="rsi-dr-field">
                <span className="rsi-dr-label">合同与补充协议明细 (JSON)</span>
                <textarea
                  className="rsi-dr-textarea"
                  value={ordersText}
                  onChange={(e) => setOrdersText(e.target.value)}
                />
              </label>
              <div className="rsi-dr-form-foot">
                <div className="rsi-dr-inline-actions">
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => setOrdersText(SAMPLE_ORDERS_JSON)}
                  >
                    载入示例
                  </Button>
                </div>
                <Button type="submit" variant="primary" pending={submitting}>
                  执行去重核查
                </Button>
              </div>
            </form>
          </div>

          {orderResult ? (
            <div className="rsi-dr-block">
              <div className="rsi-dr-block-head">
                <h3 className="rsi-dr-block-title">
                  {orderResult.symbol} 订单去重核查结果与明细台账
                </h3>
                <span className="rsi-dr-block-note">
                  {orderResult.pending_verification_range.note}
                </span>
              </div>

              <div className="rsi-dr-quad-grid">
                <div className="rsi-dr-metric-cell">
                  <span className="rsi-dr-metric-name">申报毛额</span>
                  <span className="rsi-dr-metric-primary">
                    {formatMoney(orderResult.reported_gross_total, 1)}
                  </span>
                </div>
                <div className="rsi-dr-metric-cell">
                  <span className="rsi-dr-metric-name">核查净增量</span>
                  <span className="rsi-dr-metric-primary rsi-dr-tone-success">
                    {formatMoney(orderResult.confirmed_net_total, 1)}
                  </span>
                </div>
                <div className="rsi-dr-metric-cell">
                  <span className="rsi-dr-metric-name">剔除重复口径</span>
                  <span className="rsi-dr-metric-primary rsi-dr-tone-danger">
                    {formatMoney(orderResult.duplicate_stripped_total, 1)}
                  </span>
                </div>
                <div className="rsi-dr-metric-cell">
                  <span className="rsi-dr-metric-name">待核证区间（非零处理）</span>
                  <span className="rsi-dr-metric-primary rsi-dr-tone-warning">
                    {formatMoney(orderResult.pending_verification_range.min, 1)} ~{' '}
                    {formatMoney(orderResult.pending_verification_range.max, 1)}
                  </span>
                  <span className="rsi-dr-metric-sub">
                    含待核证有效区间 {formatMoney(orderResult.effective_backlog_range.low, 1)} ~{' '}
                    {formatMoney(orderResult.effective_backlog_range.high, 1)}
                  </span>
                </div>
              </div>

              <div className="rsi-dr-table-wrap">
                <table className="rsi-dr-table">
                  <thead>
                    <tr>
                      <th>合同编号</th>
                      <th>主合同</th>
                      <th>履约义务</th>
                      <th className="is-num">申报金额</th>
                      <th className="is-num">核查净增量</th>
                      <th className="is-num">剔除额</th>
                      <th>分类判定</th>
                      <th>核查依据</th>
                    </tr>
                  </thead>
                  <tbody>
                    {orderResult.audit_rows.map((row) => (
                      <tr key={`${row.contract_id}-${row.performance_obligation_id}`}>
                        <td className="rsi-dr-num">{row.contract_id}</td>
                        <td className="rsi-dr-num">{row.parent_contract_id || '--'}</td>
                        <td className="rsi-dr-num">{row.performance_obligation_id}</td>
                        <td className="is-num">{formatMoney(row.reported_amount, 1)}</td>
                        <td className="is-num">
                          {row.pending_range
                            ? `${formatMoney(row.pending_range.min, 1)}~${formatMoney(row.pending_range.max, 1)}`
                            : formatMoney(row.net_delta, 1)}
                        </td>
                        <td className="is-num">{formatMoney(row.stripped_amount, 1)}</td>
                        <td>
                          <span
                            className={`rsi-dr-tag-text ${formatOrderClassTone(row.classification)}`}
                          >
                            {ORDER_CLASS_LABELS[row.classification] ?? row.classification}
                          </span>
                        </td>
                        <td className="rsi-dr-cell-clamp" data-tooltip={row.reason}>
                          {row.reason}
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
      {s2aTarget ? (
        <Suspense fallback={null}>
          <LazySelectToAskPopover
            open={Boolean(s2aTarget)}
            target={s2aTarget}
            anchor={s2aAnchor}
            onClose={() => setS2aTarget(null)}
          />
        </Suspense>
      ) : null}
    </section>
  );
}

const LazyLiveDataBridgeBar = lazy(() => import('../vibe/LiveDataBridgeBar'));
const LazySelectToAskPopover = lazy(() => import('../vibe/SelectToAskPopover'));

export default DeepResearchCenter;
