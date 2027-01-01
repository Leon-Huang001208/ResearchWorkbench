import { Suspense, lazy, useCallback, useEffect, useMemo, useState } from 'react';
import { Badge, Button, GlassModal, RefreshButton, StateView, StatusBanner } from '../components';
import { ShellIcon } from '../icons';
import type { SelectToAskAnchor, SelectToAskTarget } from '../vibe/SelectToAskPopover';
import '../styles/rsi600-portfolio.css';

export type PortfolioTabKey = 'ledger' | 'risk' | 'decisions' | 'attribution';
export type AccountType = 'paper_simulation' | 'personal_readonly';
export type OpportunityStage = 'candidate' | 'watchlist' | 'deep_research' | 'investable';
export type DecisionVerdict = 'buy_staged' | 'hold' | 'trim' | 'exit' | 'wait' | 'reject';

export interface PortfolioAccount {
  account_id: string;
  owner: string;
  name: string;
  account_type: AccountType;
  is_simulation: boolean;
  is_readonly: boolean;
  live_execution_enabled: false;
  base_currency: string;
  benchmark_code: string;
  note: string;
  created_at: string;
  updated_at: string;
}

export interface PortfolioPosition {
  security_id: string;
  name: string;
  holding_type: string;
  sector: string;
  lot_size: number;
  quantity: number;
  sellable_quantity: number;
  avg_cost: number;
  market_price: number;
  market_value: number;
  unrealized_pnl: number;
  realized_pnl: number;
  weight: number;
}

export interface UnresolvedOrder {
  order_id: string;
  security_id: string;
  side: string;
  unresolved_quantity: number;
  limit_price: number;
  order_status: string;
  frozen_cash_kept: number;
  updated_at: string;
}

export interface AccountSnapshot {
  account: PortfolioAccount;
  as_of: string;
  live_execution_enabled: false;
  cash_available: number;
  cash_frozen: number;
  cash_pending_settlement: number;
  cash_total: number;
  holdings_value: number;
  nav: number;
  net_external_flow: number;
  internal_transfer_net: number;
  realized_pnl: number;
  unrealized_pnl: number;
  dividend_income: number;
  total_fees: number;
  total_taxes: number;
  total_pnl: number;
  positions: PortfolioPosition[];
  unresolved_orders: UnresolvedOrder[];
  event_count: number;
}

export interface PortfolioOverviewResponse {
  owner: string;
  live_execution_enabled: false;
  disclaimer: string;
  consolidated: {
    account_count: number;
    paper_simulation_count: number;
    personal_readonly_count: number;
    total_nav: number;
    paper_simulation_nav: number;
    personal_readonly_nav: number;
    cash_available: number;
    cash_frozen: number;
    cash_pending_settlement: number;
    net_external_flow: number;
    internal_transfer_net: number;
    total_pnl: number;
    consolidated_return: number;
    accounts: AccountSnapshot[];
  };
  opportunity_summary: {
    total: number;
    investable: number;
    actionable: number;
    by_stage: Record<OpportunityStage, number>;
  };
  decision_summary: {
    total_memos: number;
    memo_groups: number;
  };
}

export interface LookthroughExposureRow {
  dimension: string;
  key: string;
  exposure: number;
  direct_exposure: number;
  indirect_exposure: number;
  limit: number;
  excess: number;
  status: 'ok' | 'breached';
  contributors: Record<string, number>;
}

export interface LookthroughRiskReport {
  overall_status: 'compliant' | 'breached';
  auto_relax_allowed: false;
  breach_count: number;
  breaches: LookthroughExposureRow[];
  limits: Record<string, number>;
  portfolio_nav: number;
  covered_weight: number;
  unknown_weight: number;
  sector_unknown_weight: number;
  cash_weight: number;
  coverage_ratio: number;
  unmapped_details: Array<{
    security_id: string;
    name: string;
    unknown_weight: number;
    reason: string;
  }>;
  drawdown_status: {
    current_drawdown: number;
    max_drawdown_budget: number;
    excess: number;
    status: 'ok' | 'breached';
  };
  exposures: Record<string, LookthroughExposureRow[]>;
}

export interface TrimTradeRecommendation {
  security_id: string;
  name: string;
  lot_size: number;
  price: number;
  sell_quantity: number;
  sell_value: number;
  sell_weight: number;
  fee_bps: number;
  fee_amount: number;
  expected_return: number;
  forgone_expected_return: number;
  risk_reduced: number;
  forgone_return_per_risk_unit: number;
}

export interface TrimScenario {
  rank: number;
  scenario_id: 'no_action' | 'min_trim_to_limit' | 'buffered_trim' | string;
  label: string;
  trades: TrimTradeRecommendation[];
  trade_count: number;
  total_sell_value: number;
  total_sell_weight: number;
  total_fees: number;
  total_forgone_expected_return: number;
  resolved_all_breaches: boolean;
  remaining_breach_count: number;
  infeasible_reason: string;
  post_risk: LookthroughRiskReport;
}

export interface TrimPlanResponse {
  auto_relax_allowed: false;
  buffer_ratio: number;
  baseline_risk: LookthroughRiskReport;
  recommended_scenario_id: string;
  scenarios: TrimScenario[];
}

export interface OpportunityItem {
  opportunity_id: string;
  security_id: string;
  name: string;
  stage: OpportunityStage;
  thesis_summary: string;
  price_limit: number | null;
  current_price: number | null;
  evidence_condition: string;
  evidence_met: boolean;
  valuation_expires_at: string;
  portfolio_constraint_ok: boolean;
  source_ref: string;
  readiness: {
    actionable: boolean;
    conditions_met: boolean;
    blocking_conditions: string[];
    evaluated_as_of: string;
  };
}

export interface DecisionTranche {
  tranche_no: number;
  weight_pct: number;
  quantity: number;
  price_condition: string;
  evidence_condition: string;
  cancel_condition: string;
}

export interface DecisionMemoItem {
  memo_id: string;
  memo_group_id: string;
  version: number;
  supersedes_memo_id: string;
  security_id: string;
  account_id: string;
  as_of: string;
  verdict: DecisionVerdict;
  evidence_refs: unknown[];
  strongest_counter_evidence: string;
  ai_recommendation: Record<string, unknown>;
  human_judgment: Record<string, unknown>;
  tranches: DecisionTranche[];
  exit_plan: Record<string, unknown>;
  restart_condition: string;
  content_hash: string;
  is_frozen: true;
  created_at: string;
}

export interface DecisionsPayload {
  opportunities: OpportunityItem[];
  memos: DecisionMemoItem[];
  summary: {
    opportunity_count: number;
    actionable_opportunity_count: number;
    memo_count: number;
    memo_group_count: number;
  };
}

export interface AttributionResponse {
  period: {
    start_date: string;
    end_date: string;
    span_days: number;
    valuation_count: number;
  };
  performance: {
    starting_nav: number;
    ending_nav: number;
    net_external_flows: number;
    internal_transfers_excluded: number;
    net_pnl: number;
    twr: number;
    mwr_annualized: number;
    mwr_period: number;
    mwr_converged: boolean;
    mwr_method: string;
    benchmark_return: number;
    active_return_twr: number;
    active_return_mwr: number;
  };
  layered_attribution: {
    target_model_return: number;
    constraint_feasibility_drag: number;
    execution_slippage_drag: number;
    fee_drag: number;
    residual_unexplained: number;
    actual_net_return: number;
    reconciled_sum: number;
    reconciliation_diff: number;
    reconciled: boolean;
  };
  human_vs_ai: {
    decision_count: number;
    agreement_count: number;
    override_count: number;
    override_win_rate: number;
    rejected_feasible_count: number;
    ai_initial_return: number;
    human_initial_return: number;
    final_executed_return: number;
    human_override_alpha: number;
    ai_collaboration_alpha: number;
    rejected_feasible_opportunity_cost: number;
    items: Array<{
      decision_id: string;
      security_id: string;
      ai_action: string;
      ai_weight: number;
      ai_contribution: number;
      human_action: string;
      human_weight: number;
      human_contribution: number;
      final_action: string;
      final_weight: number;
      final_contribution: number;
      human_override_alpha: number;
      rejected_feasible: boolean;
      rejected_opportunity_cost: number;
    }>;
  };
}

export interface PortfolioDecisionCenterProps {
  initialTab?: PortfolioTabKey;
  fetchJson?: <T>(path: string, init?: RequestInit) => Promise<T>;
}

export const PORTFOLIO_API_BASE = '/api/research/rsi-portfolio';

export const PORTFOLIO_TABS: ReadonlyArray<{ key: PortfolioTabKey; label: string }> = [
  { key: 'ledger', label: '组合账本与持仓' },
  { key: 'risk', label: '穿透风控与减仓' },
  { key: 'decisions', label: '机会池与决策书' },
  { key: 'attribution', label: '绩效与人机归因' },
];

export const ACCOUNT_TYPE_LABELS: Record<AccountType, string> = {
  paper_simulation: '模拟推演账户',
  personal_readonly: '个人只读复盘',
};

export const STAGE_LABELS: Record<OpportunityStage, string> = {
  candidate: '候选观察',
  watchlist: '跟踪列表',
  deep_research: '深度研究',
  investable: '可投资池',
};

export const VERDICT_LABELS: Record<DecisionVerdict, string> = {
  buy_staged: '分批买入',
  hold: '继续持有',
  trim: '减仓降险',
  exit: '清仓退出',
  wait: '继续等待',
  reject: '否决放弃',
};

export const BLOCKING_CONDITION_LABELS: Record<string, string> = {
  price_unobserved: '缺少当前价格',
  price_above_limit: '高于买价上限',
  evidence_condition_unmet: '关键证据未达标',
  valuation_expired: '估值已过期',
  portfolio_constraint_blocked: '组合风控受限',
};

export function buildPortfolioApiUrl(path: string, params?: Record<string, string | undefined>): string {
  const cleanPath = path.startsWith('/') ? path : `/${path}`;
  const query = new URLSearchParams();
  if (params) {
    for (const [k, v] of Object.entries(params)) {
      if (v !== undefined && v.trim() !== '') {
        query.set(k, v.trim());
      }
    }
  }
  const qs = query.toString();
  return `${PORTFOLIO_API_BASE}${cleanPath}${qs ? `?${qs}` : ''}`;
}

export function formatCurrency(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  return value.toLocaleString('zh-CN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

export function formatSignedPct(value: number | null | undefined, digits = 2): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  const pct = value * 100;
  if (Math.abs(pct) < 1e-9) return `0.${'0'.repeat(digits)}%`;
  const sign = pct > 0 ? '+' : '';
  return `${sign}${pct.toFixed(digits)}%`;
}

export function formatPlainPct(value: number | null | undefined, digits = 1): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  return `${(value * 100).toFixed(digits)}%`;
}

export function validateDecisionMemoDraft(draft: {
  securityId: string;
  asOf: string;
  strongestCounterEvidence: string;
  verdict: DecisionVerdict;
  tranchePrice: string;
  trancheEvidence: string;
  trancheCancel: string;
  exitPlan: string;
}): string | null {
  if (!draft.securityId.trim()) return '请填写证券标识（如 600519.SH）';
  if (!draft.asOf.trim()) return '请填写冻结决策日期 as_of';
  if (!draft.strongestCounterEvidence.trim()) {
    return '必须填写最强反证（strongest_counter_evidence），禁止留空';
  }
  if (draft.verdict === 'buy_staged') {
    if (!draft.tranchePrice.trim() || !draft.trancheEvidence.trim() || !draft.trancheCancel.trim()) {
      return '分批买入必须完整填写价格条件、证据条件与撤单条件';
    }
  }
  if ((draft.verdict === 'buy_staged' || draft.verdict === 'hold') && !draft.exitPlan.trim()) {
    return '买入或持有决策必须写明退出计划';
  }
  return null;
}

export function isLayeredAttributionReconciled(
  layered: AttributionResponse['layered_attribution'] | null | undefined,
): boolean {
  if (!layered) return false;
  return layered.reconciled === true && Math.abs(layered.reconciliation_diff) <= 1e-6;
}

export function computeWaterfallBarWidthPct(value: number, maxAbs: number): number {
  if (!Number.isFinite(value) || !Number.isFinite(maxAbs) || maxAbs <= 1e-9) return 0;
  return Math.min(100, Math.max(2, Math.round((Math.abs(value) / maxAbs) * 100)));
}

async function defaultFetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    credentials: 'same-origin',
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers || {}),
    },
    ...init,
  });
  const text = await res.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = { detail: text };
    }
  }
  if (!res.ok) {
    const detail =
      parsed && typeof parsed === 'object' && 'detail' in parsed
        ? String((parsed as { detail: unknown }).detail)
        : `请求失败 (${res.status})`;
    throw new Error(detail);
  }
  return parsed as T;
}

export function PortfolioDecisionCenter({
  initialTab = 'ledger',
  fetchJson = defaultFetchJson,
}: PortfolioDecisionCenterProps) {
  const [activeTab, setActiveTab] = useState<PortfolioTabKey>(initialTab);
  const [s2aTarget, setS2aTarget] = useState<SelectToAskTarget | null>(null);
  const [s2aAnchor, setS2aAnchor] = useState<SelectToAskAnchor | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const [overview, setOverview] = useState<PortfolioOverviewResponse | null>(null);
  const [selectedAccountId, setSelectedAccountId] = useState<string>('');
  const [decisions, setDecisions] = useState<DecisionsPayload | null>(null);
  const [trimPlan, setTrimPlan] = useState<TrimPlanResponse | null>(null);
  const [attribution, setAttribution] = useState<AttributionResponse | null>(null);

  // Account creation form state
  const [showAccountForm, setShowAccountForm] = useState<boolean>(false);
  const [acctName, setAcctName] = useState<string>('');
  const [acctType, setAcctType] = useState<AccountType>('paper_simulation');
  const [acctInitialCash, setAcctInitialCash] = useState<string>('1000000');
  const [acctSaving, setAcctSaving] = useState<boolean>(false);

  // Ledger event quick form state
  const [evType, setEvType] = useState<'deposit' | 'withdraw' | 'buy_fill' | 'sell_fill' | 'dividend' | 'fee'>('buy_fill');
  const [evReceiptId, setEvReceiptId] = useState<string>('');
  const [evSecurityId, setEvSecurityId] = useState<string>('600519.SH');
  const [evQuantity, setEvQuantity] = useState<string>('100');
  const [evPrice, setEvPrice] = useState<string>('1500');
  const [evAmount, setEvAmount] = useState<string>('50000');
  const [evFee, setEvFee] = useState<string>('30');
  const [evSaving, setEvSaving] = useState<boolean>(false);

  // Opportunity form state
  const [oppSecurityId, setOppSecurityId] = useState<string>('');
  const [oppName, setOppName] = useState<string>('');
  const [oppStage, setOppStage] = useState<OpportunityStage>('watchlist');
  const [oppPriceLimit, setOppPriceLimit] = useState<string>('');
  const [oppCurrentPrice, setOppCurrentPrice] = useState<string>('');
  const [oppEvidenceCond, setOppEvidenceCond] = useState<string>('');
  const [oppExpiresAt, setOppExpiresAt] = useState<string>('2026-12-31');
  const [oppSaving, setOppSaving] = useState<boolean>(false);

  // Decision memo drawer state (requires strongest_counter_evidence)
  const [memoDrawerOpen, setMemoDrawerOpen] = useState<boolean>(false);
  const [parentMemoId, setParentMemoId] = useState<string | null>(null);
  const [memoSecurityId, setMemoSecurityId] = useState<string>('');
  const [memoAsOf, setMemoAsOf] = useState<string>(new Date().toISOString().slice(0, 10));
  const [memoVerdict, setMemoVerdict] = useState<DecisionVerdict>('buy_staged');
  const [memoCounterEvidence, setMemoCounterEvidence] = useState<string>('');
  const [memoAiRec, setMemoAiRec] = useState<string>('');
  const [memoHumanJudge, setMemoHumanJudge] = useState<string>('');
  const [memoTranchePrice, setMemoTranchePrice] = useState<string>('');
  const [memoTrancheEvidence, setMemoTrancheEvidence] = useState<string>('');
  const [memoTrancheCancel, setMemoTrancheCancel] = useState<string>('');
  const [memoExitPlan, setMemoExitPlan] = useState<string>('');
  const [memoRestartCond, setMemoRestartCond] = useState<string>('');
  const [memoFormError, setMemoFormError] = useState<string | null>(null);
  const [memoSaving, setMemoSaving] = useState<boolean>(false);

  const [riskRunning, setRiskRunning] = useState<boolean>(false);
  const [attrRunning, setAttrRunning] = useState<boolean>(false);

  const loadWorkspace = useCallback(
    async (silent = false) => {
      if (silent) {
        setRefreshing(true);
      } else {
        setLoading(true);
      }
      setErrorMessage(null);
      try {
        const [ov, dec] = await Promise.all([
          fetchJson<PortfolioOverviewResponse>(buildPortfolioApiUrl('/overview')),
          fetchJson<DecisionsPayload>(buildPortfolioApiUrl('/decisions')),
        ]);
        setOverview(ov);
        setDecisions(dec);
        const accounts = ov.consolidated.accounts;
        setSelectedAccountId((prev) => {
          if (prev && accounts.some((s) => s.account.account_id === prev)) return prev;
          return accounts[0]?.account.account_id ?? '';
        });
      } catch (err) {
        setErrorMessage(err instanceof Error ? err.message : '加载组合与决策中心失败');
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

  const activeSnapshot = useMemo(() => {
    const list = overview?.consolidated.accounts ?? [];
    if (!list.length) return null;
    return list.find((s) => s.account.account_id === selectedAccountId) ?? list[0];
  }, [overview, selectedAccountId]);

  const handleCreateAccount = useCallback(async () => {
    if (!acctName.trim()) {
      setErrorMessage('请输入账户名称');
      return;
    }
    setAcctSaving(true);
    setErrorMessage(null);
    try {
      const cashNum = Number(acctInitialCash);
      await fetchJson(buildPortfolioApiUrl('/accounts'), {
        method: 'POST',
        body: JSON.stringify({
          name: acctName.trim(),
          account_type: acctType,
          live_execution_enabled: false,
          initial_cash: Number.isFinite(cashNum) && cashNum >= 0 ? cashNum : 0,
        }),
      });
      setAcctName('');
      setShowAccountForm(false);
      await loadWorkspace(true);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : '创建账户失败');
    } finally {
      setAcctSaving(false);
    }
  }, [acctInitialCash, acctName, acctType, fetchJson, loadWorkspace]);

  const handleBookEvent = useCallback(async () => {
    if (!activeSnapshot) return;
    const receipt = evReceiptId.trim() || `rcpt_${Date.now()}`;
    setEvSaving(true);
    setErrorMessage(null);
    try {
      const isTrade = evType === 'buy_fill' || evType === 'sell_fill';
      await fetchJson(
        buildPortfolioApiUrl(
          `/accounts/${encodeURIComponent(activeSnapshot.account.account_id)}/events`,
        ),
        {
          method: 'POST',
          body: JSON.stringify({
            event_type: evType,
            receipt_id: receipt,
            security_id: isTrade ? evSecurityId.trim() : '',
            quantity: isTrade ? Number(evQuantity) || 0 : 0,
            price: isTrade ? Number(evPrice) || 0 : 0,
            amount: isTrade ? 0 : Number(evAmount) || 0,
            fee: Number(evFee) || 0,
          }),
        },
      );
      setEvReceiptId('');
      await loadWorkspace(true);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : '记账事件提交失败');
    } finally {
      setEvSaving(false);
    }
  }, [activeSnapshot, evAmount, evFee, evPrice, evQuantity, evReceiptId, evSecurityId, evType, fetchJson, loadWorkspace]);

  const handleRunTrimPlan = useCallback(async () => {
    if (!activeSnapshot) return;
    setRiskRunning(true);
    setErrorMessage(null);
    try {
      const plan = await fetchJson<TrimPlanResponse>(buildPortfolioApiUrl('/risk/trim-plan'), {
        method: 'POST',
        body: JSON.stringify({
          account_id: activeSnapshot.account.account_id,
          buffer_ratio: 0.05,
        }),
      });
      setTrimPlan(plan);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : '穿透风控与减仓方案计算失败');
    } finally {
      setRiskRunning(false);
    }
  }, [activeSnapshot, fetchJson]);

  const handleCreateOpportunity = useCallback(async () => {
    if (!oppSecurityId.trim()) {
      setErrorMessage('请输入标的证券代码');
      return;
    }
    setOppSaving(true);
    setErrorMessage(null);
    try {
      await fetchJson(buildPortfolioApiUrl('/opportunities'), {
        method: 'POST',
        body: JSON.stringify({
          security_id: oppSecurityId.trim(),
          name: oppName.trim() || oppSecurityId.trim(),
          stage: oppStage,
          price_limit: oppPriceLimit.trim() ? Number(oppPriceLimit) : null,
          current_price: oppCurrentPrice.trim() ? Number(oppCurrentPrice) : null,
          evidence_condition: oppEvidenceCond.trim(),
          valuation_expires_at: oppExpiresAt.trim(),
          portfolio_constraint_ok: true,
        }),
      });
      setOppSecurityId('');
      setOppName('');
      setOppEvidenceCond('');
      await loadWorkspace(true);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : '保存机会池条目失败');
    } finally {
      setOppSaving(false);
    }
  }, [
    fetchJson,
    loadWorkspace,
    oppCurrentPrice,
    oppEvidenceCond,
    oppExpiresAt,
    oppName,
    oppPriceLimit,
    oppSecurityId,
    oppStage,
  ]);

  const openNewMemoDrawer = useCallback((fromMemo?: DecisionMemoItem) => {
    setMemoFormError(null);
    if (fromMemo) {
      setParentMemoId(fromMemo.memo_id);
      setMemoSecurityId(fromMemo.security_id);
      setMemoAsOf(new Date().toISOString().slice(0, 10));
      setMemoVerdict(fromMemo.verdict);
      setMemoCounterEvidence(fromMemo.strongest_counter_evidence);
      setMemoAiRec(String(fromMemo.ai_recommendation.summary ?? ''));
      setMemoHumanJudge(String(fromMemo.human_judgment.summary ?? ''));
      setMemoTranchePrice(fromMemo.tranches[0]?.price_condition ?? '');
      setMemoTrancheEvidence(fromMemo.tranches[0]?.evidence_condition ?? '');
      setMemoTrancheCancel(fromMemo.tranches[0]?.cancel_condition ?? '');
      setMemoExitPlan(String(fromMemo.exit_plan.summary ?? ''));
      setMemoRestartCond(fromMemo.restart_condition);
    } else {
      setParentMemoId(null);
      setMemoSecurityId('');
      setMemoAsOf(new Date().toISOString().slice(0, 10));
      setMemoVerdict('buy_staged');
      setMemoCounterEvidence('');
      setMemoAiRec('');
      setMemoHumanJudge('');
      setMemoTranchePrice('');
      setMemoTrancheEvidence('');
      setMemoTrancheCancel('');
      setMemoExitPlan('');
      setMemoRestartCond('');
    }
    setMemoDrawerOpen(true);
  }, []);

  const handleSubmitMemo = useCallback(async () => {
    const validationErr = validateDecisionMemoDraft({
      securityId: memoSecurityId,
      asOf: memoAsOf,
      strongestCounterEvidence: memoCounterEvidence,
      verdict: memoVerdict,
      tranchePrice: memoTranchePrice,
      trancheEvidence: memoTrancheEvidence,
      trancheCancel: memoTrancheCancel,
      exitPlan: memoExitPlan,
    });
    if (validationErr) {
      setMemoFormError(validationErr);
      return;
    }
    setMemoSaving(true);
    setMemoFormError(null);
    try {
      const tranches =
        memoTranchePrice.trim() || memoTrancheEvidence.trim() || memoTrancheCancel.trim()
          ? [
              {
                tranche_no: 1,
                weight_pct: 0.05,
                price_condition: memoTranchePrice.trim(),
                evidence_condition: memoTrancheEvidence.trim(),
                cancel_condition: memoTrancheCancel.trim(),
              },
            ]
          : [];
      await fetchJson(buildPortfolioApiUrl('/decisions'), {
        method: 'POST',
        body: JSON.stringify({
          security_id: memoSecurityId.trim(),
          as_of: memoAsOf.trim(),
          verdict: memoVerdict,
          strongest_counter_evidence: memoCounterEvidence.trim(),
          ai_recommendation: { summary: memoAiRec.trim() },
          human_judgment: { summary: memoHumanJudge.trim() },
          tranches,
          exit_plan: { summary: memoExitPlan.trim() },
          restart_condition: memoRestartCond.trim(),
          account_id: activeSnapshot?.account.account_id ?? '',
          parent_memo_id: parentMemoId,
        }),
      });
      setMemoDrawerOpen(false);
      await loadWorkspace(true);
    } catch (err) {
      setMemoFormError(err instanceof Error ? err.message : '冻结决策书失败');
    } finally {
      setMemoSaving(false);
    }
  }, [
    activeSnapshot,
    fetchJson,
    loadWorkspace,
    memoAiRec,
    memoAsOf,
    memoCounterEvidence,
    memoExitPlan,
    memoHumanJudge,
    memoRestartCond,
    memoSecurityId,
    memoTrancheCancel,
    memoTrancheEvidence,
    memoTranchePrice,
    memoVerdict,
    parentMemoId,
  ]);

  const handleComputeAttribution = useCallback(async () => {
    setAttrRunning(true);
    setErrorMessage(null);
    try {
      const baseNav = activeSnapshot?.nav && activeSnapshot.nav > 0 ? activeSnapshot.nav : 1000000;
      const startBasis =
        activeSnapshot?.net_external_flow && activeSnapshot.net_external_flow > 0
          ? activeSnapshot.net_external_flow
          : baseNav;
      const startDate = activeSnapshot?.account.created_at?.slice(0, 10) || '2026-01-01';
      const endDate = new Date().toISOString().slice(0, 10);
      const safeStart = startDate < endDate ? startDate : '2026-01-01';
      const res = await fetchJson<AttributionResponse>(
        buildPortfolioApiUrl('/attribution/compute'),
        {
          method: 'POST',
          body: JSON.stringify({
            valuations: [
              { date: safeStart, nav: startBasis, external_flow: 0 },
              { date: endDate, nav: baseNav, external_flow: 0 },
            ],
            benchmark_return: 0.03,
            fee_drag:
              activeSnapshot && startBasis > 0
                ? -(activeSnapshot.total_fees + activeSnapshot.total_taxes) / startBasis
                : 0,
            decisions: [],
          }),
        },
      );
      setAttribution(res);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : '绩效与归因计算失败');
    } finally {
      setAttrRunning(false);
    }
  }, [activeSnapshot, fetchJson]);

  const waterfallRows = useMemo(() => {
    if (!attribution) return [];
    const l = attribution.layered_attribution;
    return [
      { key: 'target', label: '目标模型收益', value: l.target_model_return },
      { key: 'feasibility', label: '约束可行性损耗', value: l.constraint_feasibility_drag },
      { key: 'slippage', label: '执行滑点损耗', value: l.execution_slippage_drag },
      { key: 'fee', label: '交易费用损耗', value: l.fee_drag },
      { key: 'residual', label: '未解释残差', value: l.residual_unexplained },
      { key: 'actual', label: '实际净收益', value: l.actual_net_return },
    ];
  }, [attribution]);

  const waterfallMaxAbs = useMemo(() => {
    return waterfallRows.reduce((acc, row) => Math.max(acc, Math.abs(row.value)), 0.0001);
  }, [waterfallRows]);

  if (loading && !overview) {
    return (
      <section className="rsi600-portfolio" data-rsi600-portfolio="">
        <StateView variant="loading" layout="table" title="正在加载组合与决策中心" />
      </section>
    );
  }

  const totalNav = overview?.consolidated.total_nav ?? 0;
  const breachCount = trimPlan?.baseline_risk.breach_count ?? 0;
  const pendingOpps = decisions?.summary.opportunity_count ?? overview?.opportunity_summary.total ?? 0;
  const twrLabel = attribution ? formatSignedPct(attribution.performance.twr) : formatSignedPct(overview?.consolidated.consolidated_return ?? 0);
  const mwrLabel = attribution ? formatSignedPct(attribution.performance.mwr_annualized) : '—';

  return (
    <section className="rsi600-portfolio" data-rsi600-portfolio="">
      <header className="rsi600-portfolio-header" data-rsi600-portfolio-header="">
        <div className="rsi600-portfolio-title-wrap">
          <h2 className="rsi600-portfolio-title">
            组合与决策中心 · 仅模拟与只读复盘，禁止实盘下单
          </h2>
          <p className="rsi600-portfolio-subtitle">
            模拟推演与个人只读账本严格隔离 · 幂等事件溯源 · 严禁自动放宽风控上限 · 决策书不可篡改版本冻结
          </p>
        </div>
        <div className="rsi600-portfolio-header-actions">
          <Button
            variant="primary"
            size="sm"
            onClick={() => openNewMemoDrawer()}
          >
            <ShellIcon name="plus" className="ui-icon" />
            <span>新建决策书</span>
          </Button>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => setShowAccountForm((prev) => !prev)}
          >
            <span>新建账户</span>
          </Button>
          <RefreshButton
            loading={refreshing}
            onClick={() => void loadWorkspace(true)}
          />
        </div>
      </header>

      {errorMessage ? (
        <StatusBanner
          tone="danger"
          onDismiss={() => setErrorMessage(null)}
        >
          {errorMessage}
        </StatusBanner>
      ) : null}

      <div className="rsi600-portfolio-kpis" data-rsi600-portfolio-kpis="">
        <div className="rsi600-kpi-cell">
          <span className="rsi600-kpi-label">总资产净值</span>
          <span className="rsi600-kpi-value">{formatCurrency(totalNav)}</span>
          <span className="rsi600-kpi-sub">
            模拟 {formatCurrency(overview?.consolidated.paper_simulation_nav ?? 0)} / 只读{' '}
            {formatCurrency(overview?.consolidated.personal_readonly_nav ?? 0)}
          </span>
        </div>
        <div className="rsi600-kpi-cell">
          <span className="rsi600-kpi-label">穿透风险超限</span>
          <span
            className={`rsi600-kpi-value ${breachCount > 0 ? 'rsi600-tone-danger' : 'rsi600-tone-success'}`}
          >
            {breachCount}
          </span>
          <span className="rsi600-kpi-sub">
            {trimPlan
              ? `已穿透 ${formatPlainPct(trimPlan.baseline_risk.covered_weight)} · 未知 ${formatPlainPct(trimPlan.baseline_risk.unknown_weight)}`
              : '运行穿透检查核验集中度'}
          </span>
        </div>
        <div className="rsi600-kpi-cell">
          <span className="rsi600-kpi-label">机会池待审</span>
          <span className="rsi600-kpi-value">{pendingOpps}</span>
          <span className="rsi600-kpi-sub">
            已满足条件 {decisions?.summary.actionable_opportunity_count ?? 0} · 决策书{' '}
            {decisions?.summary.memo_count ?? 0} 份
          </span>
        </div>
        <div className="rsi600-kpi-cell">
          <span className="rsi600-kpi-label">TWR / MWR 回报</span>
          <span className="rsi600-kpi-value">
            {twrLabel}
            <span className="rsi600-kpi-sub">/ {mwrLabel}</span>
          </span>
          <span className="rsi600-kpi-sub">
            {attribution
              ? `归因核对误差 ${attribution.layered_attribution.reconciliation_diff.toExponential(1)}`
              : '不含内部划转虚增收益'}
          </span>
        </div>
      </div>

      <nav className="rsi600-tabs" role="tablist" aria-label="组合与决策中心视图" data-rsi600-portfolio-tabs="">
        {PORTFOLIO_TABS.map((tab) => (
          <button
            key={tab.key}
            type="button"
            role="tab"
            aria-selected={activeTab === tab.key}
            className="rsi600-tab-btn"
            onClick={() => setActiveTab(tab.key)}
          >
            <span>{tab.label}</span>
          </button>
        ))}
      </nav>

      {showAccountForm ? (
        <div className="rsi600-form-panel" data-rsi600-account-form="">
          <div className="rsi600-subsection-head">
            <h3 className="rsi600-subsection-title">新建组合账本账户（强制禁止实盘下单）</h3>
          </div>
          <div className="rsi600-form-grid">
            <label className="rsi600-field">
              <span className="rsi600-field-label">账户名称</span>
              <input
                className="rsi600-input"
                value={acctName}
                onChange={(e) => setAcctName(e.target.value)}
                placeholder="例如：红利低波模拟盘"
              />
            </label>
            <label className="rsi600-field">
              <span className="rsi600-field-label">账户隔离类型</span>
              <select
                className="rsi600-select"
                value={acctType}
                onChange={(e) => setAcctType(e.target.value as AccountType)}
              >
                <option value="paper_simulation">模拟推演账户 (paper_simulation)</option>
                <option value="personal_readonly">个人只读复盘 (personal_readonly)</option>
              </select>
            </label>
            <label className="rsi600-field">
              <span className="rsi600-field-label">初始入金</span>
              <input
                className="rsi600-input rsi600-num"
                type="number"
                min="0"
                step="1000"
                value={acctInitialCash}
                onChange={(e) => setAcctInitialCash(e.target.value)}
              />
            </label>
            <div className="rsi600-form-actions">
              <Button variant="ghost" size="sm" onClick={() => setShowAccountForm(false)}>
                取消
              </Button>
              <Button variant="primary" size="sm" pending={acctSaving} onClick={() => void handleCreateAccount()}>
                创建
              </Button>
            </div>
          </div>
        </div>
      ) : null}

      {activeTab === 'ledger' ? (
        <div className="rsi600-section" data-rsi600-tab-panel="ledger">
          <div className="rsi600-account-strip">
            {(overview?.consolidated.accounts ?? []).map((snap) => {
              const isSelected = snap.account.account_id === activeSnapshot?.account.account_id;
              return (
                <button
                  key={snap.account.account_id}
                  type="button"
                  className="rsi600-account-btn"
                  aria-pressed={isSelected}
                  onClick={() => setSelectedAccountId(snap.account.account_id)}
                >
                  <span>{snap.account.name}</span>
                  <Badge tone={snap.account.is_simulation ? 'info' : 'neutral'} size="sm">
                    {ACCOUNT_TYPE_LABELS[snap.account.account_type]}
                  </Badge>
                </button>
              );
            })}
          </div>

          {activeSnapshot ? (
            <>
              <div className="rsi600-cash-grid" data-rsi600-cash-buckets="">
                <div className="rsi600-metric-item">
                  <span className="rsi600-metric-label">可用现金</span>
                  <span className="rsi600-metric-val">{formatCurrency(activeSnapshot.cash_available)}</span>
                </div>
                <div className="rsi600-metric-item">
                  <span className="rsi600-metric-label">冻结现金（在途委买）</span>
                  <span className="rsi600-metric-val">{formatCurrency(activeSnapshot.cash_frozen)}</span>
                </div>
                <div className="rsi600-metric-item">
                  <span className="rsi600-metric-label">在途待结算资金</span>
                  <span className="rsi600-metric-val">
                    {formatCurrency(activeSnapshot.cash_pending_settlement)}
                  </span>
                </div>
                <div className="rsi600-metric-item">
                  <span className="rsi600-metric-label">账户净值 / 累计盈亏</span>
                  <span className="rsi600-metric-val">
                    {formatCurrency(activeSnapshot.nav)}
                    {' · '}
                    <span
                      className={
                        activeSnapshot.total_pnl > 0
                          ? 'rsi600-tone-up'
                          : activeSnapshot.total_pnl < 0
                            ? 'rsi600-tone-down'
                            : 'rsi600-muted'
                      }
                    >
                      {formatCurrency(activeSnapshot.total_pnl)}
                    </span>
                  </span>
                </div>
              </div>

              <div className="rsi600-subsection">
                <div className="rsi600-subsection-head">
                  <h3 className="rsi600-subsection-title">持仓明细（按稳定证券标识还原）</h3>
                  <span className="rsi600-subsection-meta">
                    截至 {activeSnapshot.as_of} · 事件数 {activeSnapshot.event_count} · 实盘权限已永久关闭
                  </span>
                </div>
                {activeSnapshot.positions.length === 0 ? (
                  <StateView variant="empty" title="当前账户暂无持仓">
                    可通过下方幂等事件账本录入成交、分红或资金划转。
                  </StateView>
                ) : (
                  <div className="rsi600-table-scroll">
                    <table className="rsi600-table">
                      <thead>
                        <tr>
                          <th>证券标识</th>
                          <th>名称 / 行业</th>
                          <th className="is-num">持仓数量</th>
                          <th className="is-num">可卖数量</th>
                          <th className="is-num">持仓均价</th>
                          <th className="is-num">最新估值价</th>
                          <th className="is-num">持仓市值</th>
                          <th className="is-num">浮盈亏</th>
                          <th className="is-num">组合权重</th>
                          <th>交互</th>
                        </tr>
                      </thead>
                      <tbody>
                        {activeSnapshot.positions.map((pos) => (
                          <tr key={pos.security_id}>
                            <td className="rsi600-num">{pos.security_id}</td>
                            <td>
                              {pos.name}
                              {pos.sector ? <span className="rsi600-muted"> · {pos.sector}</span> : null}
                            </td>
                            <td className="is-num">{pos.quantity}</td>
                            <td className="is-num">{pos.sellable_quantity}</td>
                            <td className="is-num">{formatCurrency(pos.avg_cost)}</td>
                            <td className="is-num">{formatCurrency(pos.market_price)}</td>
                            <td className="is-num">{formatCurrency(pos.market_value)}</td>
                            <td
                              className={`is-num ${pos.unrealized_pnl > 0 ? 'rsi600-tone-up' : pos.unrealized_pnl < 0 ? 'rsi600-tone-down' : ''}`}
                            >
                              {formatCurrency(pos.unrealized_pnl)}
                            </td>
                            <td className="is-num">{formatPlainPct(pos.weight)}</td>
                            <td>
                              <Button
                                type="button"
                                variant="ghost"
                                size="sm"
                                data-s2a-trigger={`portfolio-row-${pos.security_id}`}
                                onClick={(e) => {
                                  const rect = e.currentTarget.getBoundingClientRect();
                                  setS2aAnchor({ top: rect.bottom + 6, left: Math.max(16, rect.left - 240) });
                                  setS2aTarget({
                                    sourceModule: 'portfolio',
                                    selectionKind: 'table_row',
                                    label: `${pos.name} (${pos.security_id}) 持仓分析`,
                                    symbol: pos.security_id,
                                    asOf: activeSnapshot.as_of,
                                    metrics: {
                                      持仓数量: pos.quantity,
                                      持仓均价: formatCurrency(pos.avg_cost),
                                      最新估值价: formatCurrency(pos.market_price),
                                      持仓市值: formatCurrency(pos.market_value),
                                      浮盈亏: formatCurrency(pos.unrealized_pnl),
                                      组合权重: formatPlainPct(pos.weight),
                                    },
                                  });
                                }}
                              >
                                <ShellIcon name="spark" />
                                <span>划选即问</span>
                              </Button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              <div className="rsi600-form-panel">
                <div className="rsi600-subsection-head">
                  <h3 className="rsi600-subsection-title">追加幂等账本事件（receipt_id 防重入）</h3>
                </div>
                <div className="rsi600-form-grid">
                  <label className="rsi600-field">
                    <span className="rsi600-field-label">事件类型</span>
                    <select
                      className="rsi600-select"
                      value={evType}
                      onChange={(e) => setEvType(e.target.value as typeof evType)}
                    >
                      <option value="buy_fill">买入成交 (buy_fill)</option>
                      <option value="sell_fill">卖出成交 (sell_fill)</option>
                      <option value="deposit">外部入金 (deposit)</option>
                      <option value="withdraw">外部出金 (withdraw)</option>
                      <option value="dividend">现金分红 (dividend)</option>
                      <option value="fee">独立费用 (fee)</option>
                    </select>
                  </label>
                  <label className="rsi600-field">
                    <span className="rsi600-field-label">幂等回执号 receipt_id</span>
                    <input
                      className="rsi600-input"
                      value={evReceiptId}
                      onChange={(e) => setEvReceiptId(e.target.value)}
                      placeholder="留空自动生成"
                    />
                  </label>
                  {evType === 'buy_fill' || evType === 'sell_fill' ? (
                    <>
                      <label className="rsi600-field">
                        <span className="rsi600-field-label">证券标识</span>
                        <input
                          className="rsi600-input"
                          value={evSecurityId}
                          onChange={(e) => setEvSecurityId(e.target.value)}
                        />
                      </label>
                      <label className="rsi600-field">
                        <span className="rsi600-field-label">数量</span>
                        <input
                          className="rsi600-input rsi600-num"
                          type="number"
                          value={evQuantity}
                          onChange={(e) => setEvQuantity(e.target.value)}
                        />
                      </label>
                      <label className="rsi600-field">
                        <span className="rsi600-field-label">成交均价</span>
                        <input
                          className="rsi600-input rsi600-num"
                          type="number"
                          value={evPrice}
                          onChange={(e) => setEvPrice(e.target.value)}
                        />
                      </label>
                    </>
                  ) : (
                    <label className="rsi600-field">
                      <span className="rsi600-field-label">金额</span>
                      <input
                        className="rsi600-input rsi600-num"
                        type="number"
                        value={evAmount}
                        onChange={(e) => setEvAmount(e.target.value)}
                      />
                    </label>
                  )}
                  <label className="rsi600-field">
                    <span className="rsi600-field-label">交易费用</span>
                    <input
                      className="rsi600-input rsi600-num"
                      type="number"
                      value={evFee}
                      onChange={(e) => setEvFee(e.target.value)}
                    />
                  </label>
                  <div className="rsi600-form-actions">
                    <Button variant="primary" size="sm" pending={evSaving} onClick={() => void handleBookEvent()}>
                      记账
                    </Button>
                  </div>
                </div>
              </div>
            </>
          ) : (
            <StateView variant="empty" title="尚未创建模拟或只读账户">
              点击右上角「新建账户」即可建立隔离账本。
            </StateView>
          )}
        </div>
      ) : null}

      {activeTab === 'risk' ? (
        <div className="rsi600-section" data-rsi600-tab-panel="risk">
          <div className="rsi600-subsection-head">
            <h3 className="rsi600-subsection-title">多层持仓穿透风控与最优减仓方案</h3>
            <Button
              variant="primary"
              size="sm"
              pending={riskRunning}
              disabled={!activeSnapshot}
              onClick={() => void handleRunTrimPlan()}
            >
              <ShellIcon name="shield" className="ui-icon" />
              <span>运行穿透与减仓推演</span>
            </Button>
          </div>

          {trimPlan ? (
            <>
              <StatusBanner tone={trimPlan.baseline_risk.breach_count > 0 ? 'warning' : 'success'}>
                {trimPlan.baseline_risk.breach_count > 0
                  ? `检测到 ${trimPlan.baseline_risk.breach_count} 项穿透风险超限（严禁自动放宽上限）· 已穿透权重 ${formatPlainPct(trimPlan.baseline_risk.covered_weight)} · 未知/未映射权重 ${formatPlainPct(trimPlan.baseline_risk.unknown_weight)}`
                  : `全部穿透风控指标合规 · 已穿透权重 ${formatPlainPct(trimPlan.baseline_risk.covered_weight)} · 未知/未映射权重 ${formatPlainPct(trimPlan.baseline_risk.unknown_weight)}`}
              </StatusBanner>

              {trimPlan.baseline_risk.breaches.length > 0 ? (
                <div className="rsi600-subsection">
                  <h4 className="rsi600-subsection-title">当前超限清单</h4>
                  <div className="rsi600-table-scroll">
                    <table className="rsi600-table">
                      <thead>
                        <tr>
                          <th>风控维度</th>
                          <th>风险标的 / 节点</th>
                          <th className="is-num">直接敞口</th>
                          <th className="is-num">ETF/基金穿透</th>
                          <th className="is-num">合计敞口</th>
                          <th className="is-num">硬上限</th>
                          <th className="is-num">超限幅度</th>
                        </tr>
                      </thead>
                      <tbody>
                        {trimPlan.baseline_risk.breaches.map((b) => (
                          <tr key={`${b.dimension}:${b.key}`}>
                            <td>{b.dimension}</td>
                            <td>{b.key}</td>
                            <td className="is-num">{formatPlainPct(b.direct_exposure)}</td>
                            <td className="is-num">{formatPlainPct(b.indirect_exposure)}</td>
                            <td className="is-num rsi600-tone-danger">{formatPlainPct(b.exposure)}</td>
                            <td className="is-num">{formatPlainPct(b.limit)}</td>
                            <td className="is-num rsi600-tone-danger">{formatSignedPct(b.excess)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              ) : null}

              <div className="rsi600-subsection" data-rsi600-trim-scenarios="">
                <h4 className="rsi600-subsection-title">
                  减仓方案排序对比（按单位降险放弃预期收益最低优先 · 严格遵循整数手与可卖股数）
                </h4>
                <div className="rsi600-table-scroll">
                  <table className="rsi600-table">
                    <thead>
                      <tr>
                        <th>排序</th>
                        <th>方案</th>
                        <th>合规状态</th>
                        <th className="is-num">拟减仓笔数</th>
                        <th className="is-num">卖出金额</th>
                        <th className="is-num">预估费用</th>
                        <th className="is-num">放弃预期收益</th>
                        <th className="is-num">剩余超限项</th>
                      </tr>
                    </thead>
                    <tbody>
                      {trimPlan.scenarios.map((sc) => (
                        <tr key={sc.scenario_id}>
                          <td className="rsi600-num">#{sc.rank}</td>
                          <td>
                            {sc.label}
                            {sc.infeasible_reason ? (
                              <div className="rsi600-muted">{sc.infeasible_reason}</div>
                            ) : null}
                          </td>
                          <td>
                            <Badge tone={sc.resolved_all_breaches ? 'success' : 'danger'} size="sm">
                              {sc.resolved_all_breaches ? '全部合规' : '仍有超限'}
                            </Badge>
                          </td>
                          <td className="is-num">{sc.trade_count}</td>
                          <td className="is-num">{formatCurrency(sc.total_sell_value)}</td>
                          <td className="is-num">{formatCurrency(sc.total_fees)}</td>
                          <td className="is-num">{formatPlainPct(sc.total_forgone_expected_return, 2)}</td>
                          <td className="is-num">{sc.remaining_breach_count}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          ) : (
            <StateView variant="empty" title="尚未运行穿透风控分析">
              点击右上角「运行穿透与减仓推演」，系统将展开个股与 ETF/基金底层公司、行业、共同客户及供应链节点敞口，并显式揭示未映射未知权重。
            </StateView>
          )}
        </div>
      ) : null}

      {activeTab === 'decisions' ? (
        <div className="rsi600-section" data-rsi600-tab-panel="decisions">
          <div className="rsi600-subsection">
            <div className="rsi600-subsection-head">
              <h3 className="rsi600-subsection-title">机会池与等待条件（Q197）</h3>
              <span className="rsi600-subsection-meta">
                共 {decisions?.opportunities.length ?? 0} 条 · 满足全部等待条件{' '}
                {decisions?.summary.actionable_opportunity_count ?? 0} 条
              </span>
            </div>

            {(decisions?.opportunities.length ?? 0) === 0 ? (
              <StateView variant="empty" title="机会池暂无标的">
                在下方录入候选标的与价格、证据、估值有效期和组合约束等待条件。
              </StateView>
            ) : (
              <div className="rsi600-table-scroll">
                <table className="rsi600-table">
                  <thead>
                    <tr>
                      <th>标的</th>
                      <th>阶段</th>
                      <th className="is-num">买价上限</th>
                      <th className="is-num">当前价</th>
                      <th>证据条件</th>
                      <th>估值有效期</th>
                      <th>可执行状态</th>
                    </tr>
                  </thead>
                  <tbody>
                    {decisions?.opportunities.map((opp) => (
                      <tr key={opp.opportunity_id}>
                        <td>
                          <span className="rsi600-num">{opp.security_id}</span>
                          {opp.name !== opp.security_id ? (
                            <span className="rsi600-muted"> · {opp.name}</span>
                          ) : null}
                        </td>
                        <td>
                          <Badge tone={opp.stage === 'investable' ? 'info' : 'neutral'} size="sm">
                            {STAGE_LABELS[opp.stage]}
                          </Badge>
                        </td>
                        <td className="is-num">{formatCurrency(opp.price_limit)}</td>
                        <td className="is-num">{formatCurrency(opp.current_price)}</td>
                        <td>{opp.evidence_condition || '—'}</td>
                        <td className="rsi600-num">{opp.valuation_expires_at || '—'}</td>
                        <td>
                          {opp.readiness.actionable ? (
                            <Badge tone="success" size="sm">条件齐备</Badge>
                          ) : (
                            <span className="rsi600-muted">
                              {opp.readiness.blocking_conditions
                                .map((c) => BLOCKING_CONDITION_LABELS[c] ?? c)
                                .join(' / ') || '待升入可投资池'}
                            </span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            <div className="rsi600-form-panel">
              <div className="rsi600-form-grid">
                <label className="rsi600-field">
                  <span className="rsi600-field-label">证券代码</span>
                  <input
                    className="rsi600-input"
                    value={oppSecurityId}
                    onChange={(e) => setOppSecurityId(e.target.value)}
                    placeholder="如 600900.SH"
                  />
                </label>
                <label className="rsi600-field">
                  <span className="rsi600-field-label">名称</span>
                  <input
                    className="rsi600-input"
                    value={oppName}
                    onChange={(e) => setOppName(e.target.value)}
                    placeholder="长江电力"
                  />
                </label>
                <label className="rsi600-field">
                  <span className="rsi600-field-label">机会池阶段</span>
                  <select
                    className="rsi600-select"
                    value={oppStage}
                    onChange={(e) => setOppStage(e.target.value as OpportunityStage)}
                  >
                    <option value="candidate">候选观察</option>
                    <option value="watchlist">跟踪列表</option>
                    <option value="deep_research">深度研究</option>
                    <option value="investable">可投资池</option>
                  </select>
                </label>
                <label className="rsi600-field">
                  <span className="rsi600-field-label">目标买价上限</span>
                  <input
                    className="rsi600-input rsi600-num"
                    type="number"
                    value={oppPriceLimit}
                    onChange={(e) => setOppPriceLimit(e.target.value)}
                  />
                </label>
                <label className="rsi600-field">
                  <span className="rsi600-field-label">当前价</span>
                  <input
                    className="rsi600-input rsi600-num"
                    type="number"
                    value={oppCurrentPrice}
                    onChange={(e) => setOppCurrentPrice(e.target.value)}
                  />
                </label>
                <label className="rsi600-field">
                  <span className="rsi600-field-label">证据触发条件</span>
                  <input
                    className="rsi600-input"
                    value={oppEvidenceCond}
                    onChange={(e) => setOppEvidenceCond(e.target.value)}
                    placeholder="例如：季报毛利率回升至 >35%"
                  />
                </label>
                <label className="rsi600-field">
                  <span className="rsi600-field-label">估值有效期</span>
                  <input
                    className="rsi600-input rsi600-num"
                    value={oppExpiresAt}
                    onChange={(e) => setOppExpiresAt(e.target.value)}
                  />
                </label>
                <div className="rsi600-form-actions">
                  <Button
                    variant="primary"
                    size="sm"
                    pending={oppSaving}
                    onClick={() => void handleCreateOpportunity()}
                  >
                    入池
                  </Button>
                </div>
              </div>
            </div>
          </div>

          <div className="rsi600-subsection" data-rsi600-decision-memos="">
            <div className="rsi600-subsection-head">
              <h3 className="rsi600-subsection-title">不可篡改版本化决策书（强制最强反证）</h3>
              <Button variant="primary" size="sm" onClick={() => openNewMemoDrawer()}>
                <ShellIcon name="document" className="ui-icon" />
                <span>撰写决策书</span>
              </Button>
            </div>

            {(decisions?.memos.length ?? 0) === 0 ? (
              <StateView variant="empty" title="暂无已冻结决策书">
                每份决策书都将冻结 as_of、证据引用、最强反证、AI 建议与人工判断，后续修订自动生成新版本。
              </StateView>
            ) : (
              <div>
                {decisions?.memos.map((memo) => (
                  <article key={memo.memo_id} className="rsi600-memo-item">
                    <div className="rsi600-memo-head">
                      <div>
                        <strong className="rsi600-num">{memo.security_id}</strong>
                        {' · '}
                        <Badge tone="info" size="sm">
                          {VERDICT_LABELS[memo.verdict]}
                        </Badge>
                        {' · '}
                        <span className="rsi600-muted rsi600-num">
                          v{memo.version} · as_of {memo.as_of} · 已冻结
                        </span>
                      </div>
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => openNewMemoDrawer(memo)}
                      >
                        修订新版本
                      </Button>
                    </div>
                    <p className="rsi600-memo-counter">
                      最强反证：{memo.strongest_counter_evidence}
                    </p>
                    <div className="rsi600-muted">
                      分批计划 {memo.tranches.length} 笔 · 哈希 {memo.content_hash.slice(0, 12)}
                      {memo.restart_condition ? ` · 重启条件：${memo.restart_condition}` : ''}
                    </div>
                  </article>
                ))}
              </div>
            )}
          </div>
        </div>
      ) : null}

      {activeTab === 'attribution' ? (
        <div className="rsi600-section" data-rsi600-tab-panel="attribution">
          <div className="rsi600-subsection-head">
            <h3 className="rsi600-subsection-title">真实绩效、分层步进归因与人机贡献对比</h3>
            <Button
              variant="primary"
              size="sm"
              pending={attrRunning}
              onClick={() => void handleComputeAttribution()}
            >
              <ShellIcon name="chart" className="ui-icon" />
              <span>计算归因</span>
            </Button>
          </div>

          {attribution ? (
            <>
              <div className="rsi600-cash-grid">
                <div className="rsi600-metric-item">
                  <span className="rsi600-metric-label">净盈亏（排除内部划转）</span>
                  <span className="rsi600-metric-val">
                    {formatCurrency(attribution.performance.net_pnl)}
                  </span>
                </div>
                <div className="rsi600-metric-item">
                  <span className="rsi600-metric-label">时间加权收益 TWR</span>
                  <span className="rsi600-metric-val">
                    {formatSignedPct(attribution.performance.twr)}
                  </span>
                </div>
                <div className="rsi600-metric-item">
                  <span className="rsi600-metric-label">资金加权年化 MWR / XIRR</span>
                  <span className="rsi600-metric-val">
                    {formatSignedPct(attribution.performance.mwr_annualized)}
                  </span>
                </div>
                <div className="rsi600-metric-item">
                  <span className="rsi600-metric-label">相对基准超额（TWR）</span>
                  <span className="rsi600-metric-val">
                    {formatSignedPct(attribution.performance.active_return_twr)}
                  </span>
                </div>
              </div>

              <div className="rsi600-subsection" data-rsi600-attribution-waterfall="">
                <div className="rsi600-subsection-head">
                  <h4 className="rsi600-subsection-title">分层步进替代归因瀑布图</h4>
                  <Badge
                    tone={isLayeredAttributionReconciled(attribution.layered_attribution) ? 'success' : 'danger'}
                    size="sm"
                  >
                    {isLayeredAttributionReconciled(attribution.layered_attribution)
                      ? '严格核平 (≤1e-6)'
                      : '存在核对差异'}
                  </Badge>
                </div>
                <div className="rsi600-waterfall-list">
                  {waterfallRows.map((row) => {
                    const sign = row.value > 1e-9 ? 'pos' : row.value < -1e-9 ? 'neg' : 'zero';
                    const widthPct = computeWaterfallBarWidthPct(row.value, waterfallMaxAbs);
                    return (
                      <div key={row.key} className="rsi600-waterfall-row">
                        <span>{row.label}</span>
                        <div className="rsi600-waterfall-track">
                          <div
                            className="rsi600-waterfall-bar"
                            data-sign={sign}
                            style={{ inlineSize: `${widthPct}%` }}
                          />
                        </div>
                        <span className="is-num rsi600-num">{formatSignedPct(row.value, 3)}</span>
                      </div>
                    );
                  })}
                </div>
              </div>

              <div className="rsi600-subsection" data-rsi600-human-vs-ai="">
                <div className="rsi600-subsection-head">
                  <h4 className="rsi600-subsection-title">人机独立初始判断归因对比（Q252 / Q311 / Q438）</h4>
                  <span className="rsi600-subsection-meta">
                    AI 初始 {formatSignedPct(attribution.human_vs_ai.ai_initial_return)} · 人工初始{' '}
                    {formatSignedPct(attribution.human_vs_ai.human_initial_return)} · 最终执行{' '}
                    {formatSignedPct(attribution.human_vs_ai.final_executed_return)} · 否决可行提案机会成本{' '}
                    {formatSignedPct(attribution.human_vs_ai.rejected_feasible_opportunity_cost)}
                  </span>
                </div>
                <div className="rsi600-table-scroll">
                  <table className="rsi600-table">
                    <thead>
                      <tr>
                        <th>决策编号</th>
                        <th>标的</th>
                        <th>AI 初始动作</th>
                        <th className="is-num">AI 初始贡献</th>
                        <th>人工初始动作</th>
                        <th className="is-num">人工初始贡献</th>
                        <th>最终执行</th>
                        <th className="is-num">人工改判超额</th>
                        <th className="is-num">被拒可行机会成本</th>
                      </tr>
                    </thead>
                    <tbody>
                      {attribution.human_vs_ai.items.length === 0 ? (
                        <tr>
                          <td colSpan={9} className="rsi600-muted">
                            暂无已结算人机对照决策样本。
                          </td>
                        </tr>
                      ) : (
                        attribution.human_vs_ai.items.map((item) => (
                          <tr key={item.decision_id}>
                            <td className="rsi600-num">{item.decision_id}</td>
                            <td className="rsi600-num">{item.security_id}</td>
                            <td>{item.ai_action}</td>
                            <td className="is-num">{formatSignedPct(item.ai_contribution)}</td>
                            <td>{item.human_action}</td>
                            <td className="is-num">{formatSignedPct(item.human_contribution)}</td>
                            <td>{item.final_action}</td>
                            <td
                              className={`is-num ${item.human_override_alpha > 0 ? 'rsi600-tone-up' : item.human_override_alpha < 0 ? 'rsi600-tone-down' : ''}`}
                            >
                              {formatSignedPct(item.human_override_alpha)}
                            </td>
                            <td className="is-num">{formatSignedPct(item.rejected_opportunity_cost)}</td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          ) : (
            <StateView variant="empty" title="尚未运行绩效与人机归因">
              点击右上角「计算归因」，系统将输出 TWR、MWR/XIRR、误差不超过 1e-6 的分层归因瀑布图，以及 AI 与人工独立初始判断贡献对比表。
            </StateView>
          )}
        </div>
      ) : null}

      <GlassModal
        title={parentMemoId ? '修订决策书（自动冻结新版本，保留历史版本）' : '新建不可篡改决策书'}
        open={memoDrawerOpen}
        onClose={() => setMemoDrawerOpen(false)}
        drawer
        size="md"
        footer={
          <div className="rsi600-form-actions">
            <Button variant="ghost" size="sm" onClick={() => setMemoDrawerOpen(false)}>
              取消
            </Button>
            <Button variant="primary" size="sm" pending={memoSaving} onClick={() => void handleSubmitMemo()}>
              冻结
            </Button>
          </div>
        }
      >
        <div className="rsi600-drawer-stack" data-rsi600-memo-drawer="">
          {memoFormError ? (
            <p className="rsi600-inline-error" role="alert">
              {memoFormError}
            </p>
          ) : null}
          <label className="rsi600-field">
            <span className="rsi600-field-label">证券标识</span>
            <input
              className="rsi600-input"
              value={memoSecurityId}
              onChange={(e) => setMemoSecurityId(e.target.value)}
              placeholder="如 600519.SH"
            />
          </label>
          <label className="rsi600-field">
            <span className="rsi600-field-label">冻结时点 as_of</span>
            <input
              className="rsi600-input rsi600-num"
              value={memoAsOf}
              onChange={(e) => setMemoAsOf(e.target.value)}
            />
          </label>
          <label className="rsi600-field">
            <span className="rsi600-field-label">决策结论</span>
            <select
              className="rsi600-select"
              value={memoVerdict}
              onChange={(e) => setMemoVerdict(e.target.value as DecisionVerdict)}
            >
              <option value="buy_staged">分批买入 (buy_staged)</option>
              <option value="hold">继续持有 (hold)</option>
              <option value="trim">减仓降险 (trim)</option>
              <option value="exit">清仓退出 (exit)</option>
              <option value="wait">继续等待 (wait)</option>
              <option value="reject">否决放弃 (reject)</option>
            </select>
          </label>
          <label className="rsi600-field">
            <span className="rsi600-field-label">最强反证（必填 · 禁止留空）</span>
            <textarea
              className="rsi600-textarea"
              value={memoCounterEvidence}
              onChange={(e) => setMemoCounterEvidence(e.target.value)}
              placeholder="写明最可能导致本次判断失效的反面证据与证伪条件"
            />
          </label>
          <label className="rsi600-field">
            <span className="rsi600-field-label">AI 独立初始建议</span>
            <input
              className="rsi600-input"
              value={memoAiRec}
              onChange={(e) => setMemoAiRec(e.target.value)}
              placeholder="冻结 AI 初始观点与仓位建议"
            />
          </label>
          <label className="rsi600-field">
            <span className="rsi600-field-label">人工独立判断</span>
            <input
              className="rsi600-input"
              value={memoHumanJudge}
              onChange={(e) => setMemoHumanJudge(e.target.value)}
              placeholder="冻结人工最终判断与改判理由"
            />
          </label>
          <label className="rsi600-field">
            <span className="rsi600-field-label">分批价格条件</span>
            <input
              className="rsi600-input"
              value={memoTranchePrice}
              onChange={(e) => setMemoTranchePrice(e.target.value)}
              placeholder="例如：回踩 <= 1450 元"
            />
          </label>
          <label className="rsi600-field">
            <span className="rsi600-field-label">分批证据条件</span>
            <input
              className="rsi600-input"
              value={memoTrancheEvidence}
              onChange={(e) => setMemoTrancheEvidence(e.target.value)}
              placeholder="例如：批价企稳且渠道库存去化"
            />
          </label>
          <label className="rsi600-field">
            <span className="rsi600-field-label">分批撤单条件</span>
            <input
              className="rsi600-input"
              value={memoTrancheCancel}
              onChange={(e) => setMemoTrancheCancel(e.target.value)}
              placeholder="例如：次日高开跳空 > 3% 自动撤单"
            />
          </label>
          <label className="rsi600-field">
            <span className="rsi600-field-label">退出计划</span>
            <input
              className="rsi600-input"
              value={memoExitPlan}
              onChange={(e) => setMemoExitPlan(e.target.value)}
              placeholder="例如：基本面证伪或估值超过 35x PE 分批退出"
            />
          </label>
          <label className="rsi600-field">
            <span className="rsi600-field-label">重启复审条件</span>
            <input
              className="rsi600-input"
              value={memoRestartCond}
              onChange={(e) => setMemoRestartCond(e.target.value)}
              placeholder="例如：下一季报披露后重新评估"
            />
          </label>
        </div>
      </GlassModal>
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

const LazySelectToAskPopover = lazy(() => import('../vibe/SelectToAskPopover'));

export default PortfolioDecisionCenter;
