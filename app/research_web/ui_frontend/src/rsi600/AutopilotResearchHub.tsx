import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import { Badge, Button, RefreshButton, StateView, StatusBanner, type Tone } from '../components';
import { ShellIcon } from '../icons';
import '../styles/rsi600-autopilot.css';

export type AutopilotTabKey = 'mandates' | 'team' | 'ic' | 'budget';
export type TriggerType = 'command' | 'data_event' | 'long_term_goal' | 'autonomous_scan';
export type HumanDecisionAction = 'approve' | 'defer' | 'need_evidence' | 'reject';
export type CloudEgressPolicy = 'A' | 'B' | 'C';

export interface SpecialistRole {
  role_id: string;
  name_zh: string;
  name_en: string;
  mandate: string;
  coverage_domains: string[];
  can_author: boolean;
  can_verify: boolean;
  is_independent_gate: boolean;
}

export interface MandateTask {
  task_id: string;
  mandate_id: string;
  stage_key: string;
  stage_order: number;
  title: string;
  assigned_role: string;
  depends_on: string[];
  status: string;
  estimated_cents: number;
  actual_cents: number;
  reservation_id: string | null;
  output_summary: string;
}

export interface SpecialistMemo {
  memo_id: string;
  mandate_id: string;
  stage_key: string;
  role_id: string;
  author_id: string;
  stance: string;
  summary: string;
  evidence_refs: string[];
  counter_evidence: string;
  created_at: string;
}

export interface IcVote {
  role_id: string;
  reviewer_id: string;
  vote: HumanDecisionAction;
  rationale: string;
}

export interface IcMinorityOpinion {
  role_id: string;
  reviewer_id: string;
  vote: string;
  verbatim_opinion: string;
}

export interface IcReviewRecord {
  review_id: string;
  mandate_id: string;
  votes: IcVote[];
  consensus: HumanDecisionAction;
  red_team_objection: string;
  minority_opinions: IcMinorityOpinion[];
  human_approval_required: boolean;
  live_or_sim_granted: boolean;
  created_at: string;
}

export interface HumanDecisionRecord {
  decision_id: string;
  mandate_id: string;
  decision: HumanDecisionAction;
  rationale: string;
  resume_conditions: string;
  decided_by: string;
  auto_live_trading_granted: boolean;
  created_at: string;
}

export interface DecisionPacket {
  mandate_id: string;
  title: string;
  halt_reason: string;
  stage_key: string;
  summary: string;
  recommended_actions: HumanDecisionAction[];
  red_team_highlight: string;
  minority_opinions_count: number;
  human_approval_required: boolean;
  live_trading_granted: boolean;
  simulation_auto_started: boolean;
  generated_at: string;
}

export interface MandateSummary {
  mandate_id: string;
  trigger_type: TriggerType;
  title: string;
  question: string;
  draft_id: string | null;
  sources: string[];
  budget_cap_cents: number;
  currency: string;
  status: string;
  current_stage: string;
  halt_reason: string;
  decision_packet: DecisionPacket | null;
  duplicate_of: string | null;
  created_at: string;
  updated_at: string;
}

export interface BudgetReservation {
  reservation_id: string;
  mandate_id: string | null;
  step_key: string;
  currency: string;
  estimated_cents: number;
  actual_cents: number | null;
  status: string;
  settlement_id: string | null;
  month_bucket: string;
  note: string;
  created_at: string;
  settled_at: string | null;
}

export interface MandateDetail extends MandateSummary {
  tasks: MandateTask[];
  memos: SpecialistMemo[];
  ic_reviews: IcReviewRecord[];
  decisions: HumanDecisionRecord[];
  budget_reservations: BudgetReservation[];
  budget_spent_cents: number;
  budget_reserved_cents: number;
}

export interface BudgetPolicy {
  currency: 'CNY' | 'USD';
  monthly_limit_cents: number;
  project_limit_cents: number;
  single_run_limit_cents: number;
  cloud_egress_policy: CloudEgressPolicy;
  allowed_sources: string[];
  allowed_actions: string[];
  pause_on_unknown_cost: boolean;
}

export interface BudgetLedger {
  month_bucket: string;
  currency: 'CNY' | 'USD';
  policy: BudgetPolicy;
  monthly_limit_cents: number;
  monthly_reserved_cents: number;
  monthly_settled_cents: number;
  monthly_remaining_cents: number;
  reservations: BudgetReservation[];
}

export interface KillSwitchEntry {
  scope: 'global' | 'project';
  project_id: string | null;
  paused: boolean;
  reason: string;
  paused_at: string | null;
  resumed_at: string | null;
  resumed_by: string | null;
  revision: number;
}

export interface KillSwitchStatus {
  global: KillSwitchEntry;
  projects: Record<string, KillSwitchEntry>;
  effective_paused: boolean;
  blocking_scope: string | null;
  blocking_reason: string;
}

export interface AutopilotOverview {
  team_roster: SpecialistRole[];
  mandates: MandateSummary[];
  pending_decisions: Array<{
    mandate_id: string;
    title: string;
    halt_reason: string;
    decision_packet: DecisionPacket | null;
  }>;
  ic_reviews: IcReviewRecord[];
  budget: BudgetLedger;
  kill_switch: KillSwitchStatus;
  kpis: {
    active_mandates: number;
    pending_decisions_count: number;
    monthly_remaining_cents: number;
    monthly_limit_cents: number;
    currency: string;
    kill_switch_active: boolean;
  };
}

export interface AutopilotKpiCard {
  key: 'active_mandates' | 'pending_decisions' | 'monthly_remaining' | 'kill_switch';
  label: string;
  value: string;
  sub: string;
  tone?: Tone;
}

export interface AutopilotResearchHubProps {
  currentDraftId?: string;
  accountId?: string;
  fetchJson?: <T>(path: string, init?: RequestInit) => Promise<T>;
}

export const AUTOPILOT_API_BASE = '/api/research/rsi-autopilot';
export const AUTOPILOT_API_OVERVIEW = `${AUTOPILOT_API_BASE}/overview`;
export const AUTOPILOT_API_MANDATES = `${AUTOPILOT_API_BASE}/mandates`;
export const AUTOPILOT_API_KILL_SWITCH = `${AUTOPILOT_API_BASE}/controls/kill-switch`;
export const AUTOPILOT_API_BUDGET_POLICY = `${AUTOPILOT_API_BASE}/budget/policy`;

export const AUTOPILOT_TABS: readonly { key: AutopilotTabKey; label: string }[] = [
  { key: 'mandates', label: '自主课题' },
  { key: 'team', label: '研究员团队' },
  { key: 'ic', label: '投委会审议' },
  { key: 'budget', label: '预算与权限' },
];

export const TRIGGER_TYPE_OPTIONS: readonly { value: TriggerType; label: string }[] = [
  { value: 'command', label: '指令立项' },
  { value: 'data_event', label: '数据事件触发' },
  { value: 'long_term_goal', label: '长期目标跟踪' },
  { value: 'autonomous_scan', label: '自主巡检发现' },
];

export const MANDATE_STATUS_LABELS: Record<string, string> = {
  draft: '待推进',
  running: '自主推进中',
  awaiting_human_decision: '待我决定',
  approved: '已批准',
  deferred: '已暂缓',
  rejected: '已拒绝',
  completed: '已完成',
};

export const STAGE_STATUS_LABELS: Record<string, string> = {
  pending: '待执行',
  running: '执行中',
  completed: '已完成',
  blocked: '已阻断',
  awaiting_human: '待人工拍板',
  skipped: '已跳过',
};

export const HALT_REASON_LABELS: Record<string, string> = {
  final_promotion_gate: 'M7 人类最终拍板闸门',
  kill_switch_active: '急停生效阻断派发',
  budget_cap_exceeded: '超出预算上限',
  unknown_cost_paused: '未知费用自动暂停',
  permission_boundary: '超出权限交集边界',
  missing_evidence_or_ambiguity: '存在重大歧义或缺少原件',
};

export function mandateDetailPath(mandateId: string): string {
  return `${AUTOPILOT_API_MANDATES}/${encodeURIComponent(mandateId)}`;
}

export function mandateAdvancePath(mandateId: string): string {
  return `${mandateDetailPath(mandateId)}/advance`;
}

export function mandateIcReviewPath(mandateId: string): string {
  return `${mandateDetailPath(mandateId)}/ic-review`;
}

export function mandateDecisionPath(mandateId: string): string {
  return `${mandateDetailPath(mandateId)}/decision`;
}

export function formatBudgetCents(
  cents: number | null | undefined,
  currency: string = 'CNY',
): string {
  if (typeof cents !== 'number' || !Number.isFinite(cents)) return '--';
  const symbol = currency === 'USD' ? '$' : '¥';
  return `${symbol}${(cents / 100).toFixed(2)}`;
}

export function statusTone(status: string): Tone {
  if (status === 'approved' || status === 'completed') return 'success';
  if (status === 'awaiting_human_decision' || status === 'awaiting_human' || status === 'deferred') {
    return 'warning';
  }
  if (status === 'rejected' || status === 'blocked') return 'danger';
  return 'neutral';
}

export function emptyOverview(): AutopilotOverview {
  return {
    team_roster: [],
    mandates: [],
    pending_decisions: [],
    ic_reviews: [],
    budget: {
      month_bucket: '',
      currency: 'CNY',
      policy: {
        currency: 'CNY',
        monthly_limit_cents: 50000,
        project_limit_cents: 10000,
        single_run_limit_cents: 2500,
        cloud_egress_policy: 'B',
        allowed_sources: [],
        allowed_actions: [],
        pause_on_unknown_cost: true,
      },
      monthly_limit_cents: 50000,
      monthly_reserved_cents: 0,
      monthly_settled_cents: 0,
      monthly_remaining_cents: 50000,
      reservations: [],
    },
    kill_switch: {
      global: {
        scope: 'global',
        project_id: null,
        paused: false,
        reason: '',
        paused_at: null,
        resumed_at: null,
        resumed_by: null,
        revision: 0,
      },
      projects: {},
      effective_paused: false,
      blocking_scope: null,
      blocking_reason: '',
    },
    kpis: {
      active_mandates: 0,
      pending_decisions_count: 0,
      monthly_remaining_cents: 50000,
      monthly_limit_cents: 50000,
      currency: 'CNY',
      kill_switch_active: false,
    },
  };
}

export function normalizeOverviewPayload(raw: unknown): AutopilotOverview {
  const base = emptyOverview();
  if (!raw || typeof raw !== 'object') return base;
  const obj = raw as Partial<AutopilotOverview>;
  return {
    team_roster: Array.isArray(obj.team_roster) ? obj.team_roster : base.team_roster,
    mandates: Array.isArray(obj.mandates) ? obj.mandates : base.mandates,
    pending_decisions: Array.isArray(obj.pending_decisions)
      ? obj.pending_decisions
      : base.pending_decisions,
    ic_reviews: Array.isArray(obj.ic_reviews) ? obj.ic_reviews : base.ic_reviews,
    budget: obj.budget && typeof obj.budget === 'object' ? { ...base.budget, ...obj.budget } : base.budget,
    kill_switch:
      obj.kill_switch && typeof obj.kill_switch === 'object'
        ? { ...base.kill_switch, ...obj.kill_switch }
        : base.kill_switch,
    kpis: obj.kpis && typeof obj.kpis === 'object' ? { ...base.kpis, ...obj.kpis } : base.kpis,
  };
}

export function buildAutopilotKpis(overview: AutopilotOverview | null): AutopilotKpiCard[] {
  const data = overview ?? emptyOverview();
  const { kpis, budget, kill_switch: ks } = data;
  return [
    {
      key: 'active_mandates',
      label: '活跃课题',
      value: String(kpis.active_mandates),
      sub: `共 ${data.mandates.length} 项立项记录`,
    },
    {
      key: 'pending_decisions',
      label: '待我决定',
      value: String(kpis.pending_decisions_count),
      sub: kpis.pending_decisions_count > 0 ? '需人工复核后放行' : '当前无待裁决闸门',
      tone: kpis.pending_decisions_count > 0 ? 'warning' : 'neutral',
    },
    {
      key: 'monthly_remaining',
      label: '月度预算余量',
      value: formatBudgetCents(kpis.monthly_remaining_cents, kpis.currency),
      sub: `总额 ${formatBudgetCents(kpis.monthly_limit_cents, kpis.currency)} · 已结 ${formatBudgetCents(budget.monthly_settled_cents, kpis.currency)}`,
    },
    {
      key: 'kill_switch',
      label: '急停状态',
      value: kpis.kill_switch_active ? '已急停' : '运行正常',
      sub: kpis.kill_switch_active
        ? ks.blocking_reason || '已阻断所有新派发'
        : `外发策略 ${budget.policy.cloud_egress_policy}（本地优先）`,
      tone: kpis.kill_switch_active ? 'danger' : 'success',
    },
  ];
}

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
  const payload = text ? (JSON.parse(text) as Record<string, unknown>) : {};
  if (!res.ok) {
    const detail =
      typeof payload.detail === 'string'
        ? payload.detail
        : typeof payload.message === 'string'
          ? payload.message
          : `请求失败 (${res.status})`;
    throw new Error(detail);
  }
  return payload as T;
}

export function AutopilotResearchHub({
  currentDraftId,
  fetchJson = defaultFetchJson,
}: AutopilotResearchHubProps) {
  const [overview, setOverview] = useState<AutopilotOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [banner, setBanner] = useState<{ tone: Tone; text: string } | null>(null);
  const [activeTab, setActiveTab] = useState<AutopilotTabKey>('mandates');

  const [composerOpen, setComposerOpen] = useState(false);
  const [triggerType, setTriggerType] = useState<TriggerType>('command');
  const [question, setQuestion] = useState('');
  const [budgetYuan, setBudgetYuan] = useState('50');
  const [draftBinding, setDraftBinding] = useState(currentDraftId ?? '');
  const [submitting, setSubmitting] = useState(false);

  const [selectedMandateId, setSelectedMandateId] = useState<string | null>(null);
  const [selectedDetail, setSelectedDetail] = useState<MandateDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [advancing, setAdvancing] = useState(false);
  const [deciding, setDeciding] = useState(false);
  const [decisionRationale, setDecisionRationale] = useState('');
  const [killSwitchBusy, setKillSwitchBusy] = useState(false);

  // Budget policy editor state
  const [monthlyYuan, setMonthlyYuan] = useState('500');
  const [projectYuan, setProjectYuan] = useState('100');
  const [singleYuan, setSingleYuan] = useState('25');
  const [egressPolicy, setEgressPolicy] = useState<CloudEgressPolicy>('B');
  const [policySaving, setPolicySaving] = useState(false);

  const loadMandateDetail = useCallback(
    async (mandateId: string) => {
      setDetailLoading(true);
      try {
        const detail = await fetchJson<MandateDetail>(mandateDetailPath(mandateId));
        setSelectedDetail(detail);
      } catch (err) {
        setBanner({
          tone: 'danger',
          text: err instanceof Error ? err.message : '加载课题详情失败',
        });
      } finally {
        setDetailLoading(false);
      }
    },
    [fetchJson],
  );

  const loadOverview = useCallback(
    async (silent = false) => {
      if (silent) {
        setRefreshing(true);
      } else {
        setLoading(true);
      }
      setError(null);
      try {
        const raw = await fetchJson<AutopilotOverview>(AUTOPILOT_API_OVERVIEW);
        const normalized = normalizeOverviewPayload(raw);
        setOverview(normalized);
        setMonthlyYuan(String(Math.round(normalized.budget.policy.monthly_limit_cents / 100)));
        setProjectYuan(String(Math.round(normalized.budget.policy.project_limit_cents / 100)));
        setSingleYuan(String(Math.round(normalized.budget.policy.single_run_limit_cents / 100)));
        setEgressPolicy(normalized.budget.policy.cloud_egress_policy);
        if (normalized.mandates.length > 0) {
          setSelectedMandateId((prev) => prev ?? normalized.mandates[0].mandate_id);
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : '加载自主投研总览失败');
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [fetchJson],
  );

  useEffect(() => {
    void loadOverview(false);
  }, [loadOverview]);

  useEffect(() => {
    if (selectedMandateId) {
      void loadMandateDetail(selectedMandateId);
    } else {
      setSelectedDetail(null);
    }
  }, [selectedMandateId, loadMandateDetail]);

  const kpis = useMemo(() => buildAutopilotKpis(overview), [overview]);

  const handleCreateMandate = async (event: FormEvent) => {
    event.preventDefault();
    if (!question.trim()) return;
    setSubmitting(true);
    setBanner(null);
    try {
      const capCents = Math.max(100, Math.round((Number(budgetYuan) || 50) * 100));
      const created = await fetchJson<MandateDetail>(AUTOPILOT_API_MANDATES, {
        method: 'POST',
        body: JSON.stringify({
          question: question.trim(),
          trigger_type: triggerType,
          budget_cap_cents: capCents,
          draft_id: draftBinding.trim() || null,
        }),
      });
      setQuestion('');
      setComposerOpen(false);
      setSelectedMandateId(created.mandate_id);
      setSelectedDetail(created);
      setBanner({ tone: 'success', text: `已立项自主研究课题：${created.title}` });
      await loadOverview(true);
    } catch (err) {
      setBanner({
        tone: 'danger',
        text: err instanceof Error ? err.message : '创建自主研究课题失败',
      });
    } finally {
      setSubmitting(false);
    }
  };

  const handleAdvanceMandate = async (mandateId: string) => {
    setAdvancing(true);
    setBanner(null);
    try {
      const res = await fetchJson<{
        mandate: MandateDetail;
        steps_executed: string[];
        halted: boolean;
        halt_reason: string;
      }>(mandateAdvancePath(mandateId), {
        method: 'POST',
        body: JSON.stringify({ max_steps: 6 }),
      });
      setSelectedDetail(res.mandate);
      const haltText = res.halted
        ? `；已在「${HALT_REASON_LABELS[res.halt_reason] || res.halt_reason}」自动暂停待人工决策`
        : '';
      setBanner({
        tone: res.halted ? 'warning' : 'success',
        text: `本次自主推进完成 ${res.steps_executed.length} 个阶段${haltText}`,
      });
      await loadOverview(true);
    } catch (err) {
      setBanner({
        tone: 'danger',
        text: err instanceof Error ? err.message : '自主推进失败',
      });
    } finally {
      setAdvancing(false);
    }
  };

  const handleResolveDecision = async (mandateId: string, decision: HumanDecisionAction) => {
    const rationale = decisionRationale.trim() || `人工执行：${decision}`;
    setDeciding(true);
    setBanner(null);
    try {
      const res = await fetchJson<{ mandate: MandateDetail }>(mandateDecisionPath(mandateId), {
        method: 'POST',
        body: JSON.stringify({
          decision,
          rationale,
        }),
      });
      setSelectedDetail(res.mandate);
      setDecisionRationale('');
      setBanner({ tone: 'success', text: '已记录不可变人类裁决（不会自动开启实盘交易）' });
      await loadOverview(true);
    } catch (err) {
      setBanner({
        tone: 'danger',
        text: err instanceof Error ? err.message : '提交人工决策失败',
      });
    } finally {
      setDeciding(false);
    }
  };

  const handleToggleGlobalKillSwitch = async () => {
    if (!overview) return;
    const nextPaused = !overview.kill_switch.global.paused;
    setKillSwitchBusy(true);
    setBanner(null);
    try {
      await fetchJson(AUTOPILOT_API_KILL_SWITCH, {
        method: 'POST',
        body: JSON.stringify({
          scope: 'global',
          paused: nextPaused,
          reason: nextPaused ? '人工触发全局急停，阻断所有新派发' : '人工复核完成，显式恢复运行',
        }),
      });
      setBanner({
        tone: nextPaused ? 'warning' : 'success',
        text: nextPaused
          ? '全局急停已开启：新派发已阻断，在途回执与结算继续保留'
          : '全局急停已由人工显式恢复',
      });
      await loadOverview(true);
    } catch (err) {
      setBanner({
        tone: 'danger',
        text: err instanceof Error ? err.message : '切换急停状态失败',
      });
    } finally {
      setKillSwitchBusy(false);
    }
  };

  const handleSavePolicy = async (event: FormEvent) => {
    event.preventDefault();
    setPolicySaving(true);
    setBanner(null);
    try {
      await fetchJson(AUTOPILOT_API_BUDGET_POLICY, {
        method: 'POST',
        body: JSON.stringify({
          monthly_limit_cents: Math.max(100, Math.round((Number(monthlyYuan) || 500) * 100)),
          project_limit_cents: Math.max(100, Math.round((Number(projectYuan) || 100) * 100)),
          single_run_limit_cents: Math.max(100, Math.round((Number(singleYuan) || 25) * 100)),
          currency: overview?.budget.currency ?? 'CNY',
          cloud_egress_policy: egressPolicy,
          pause_on_unknown_cost: true,
        }),
      });
      setBanner({ tone: 'success', text: '预算上限与权限策略已更新' });
      await loadOverview(true);
    } catch (err) {
      setBanner({
        tone: 'danger',
        text: err instanceof Error ? err.message : '更新预算策略失败',
      });
    } finally {
      setPolicySaving(false);
    }
  };

  if (loading && !overview) {
    return (
      <section className="rsi-ap-hub" aria-label="AI 自主投研编排工作台">
        <StateView variant="loading" layout="detail" title="正在加载自主投研编排工作台">
          正在核对研究员团队、预算账本与急停闸门状态…
        </StateView>
      </section>
    );
  }

  if (error && !overview) {
    return (
      <section className="rsi-ap-hub" aria-label="AI 自主投研编排工作台">
        <StateView
          variant="error"
          title="无法加载自主投研工作台"
          action={<Button onClick={() => void loadOverview(false)}>重试</Button>}
        >
          {error}
        </StateView>
      </section>
    );
  }

  const data = overview ?? emptyOverview();
  const isGlobalPaused = data.kill_switch.global.paused;
  const redTeamMemo = selectedDetail?.memos.find((m) => m.role_id === 'red_team_auditor' && m.counter_evidence);
  const latestIc = selectedDetail?.ic_reviews[0] ?? null;

  return (
    <section className="rsi-ap-hub" aria-label="AI 自主投研编排工作台">
      <header className="rsi-ap-head">
        <div className="rsi-ap-title-group">
          <h2 className="rsi-ap-title">AI 自主投研编排</h2>
          <p className="rsi-ap-subtitle">M1–M7 自主推进 · 独立复核防自审 · 红队反证 · 预算与急停硬闸门</p>
        </div>
        <div className="rsi-ap-actions">
          <Button
            variant="primary"
            size="sm"
            onClick={() => setComposerOpen((open) => !open)}
            pressed={composerOpen}
          >
            <ShellIcon name="plus" className="ui-icon" />
            <span>发起自主研究</span>
          </Button>
          <Button
            variant={isGlobalPaused ? 'secondary' : 'danger'}
            size="sm"
            pending={killSwitchBusy}
            onClick={() => void handleToggleGlobalKillSwitch()}
          >
            <ShellIcon name={isGlobalPaused ? 'play' : 'stop'} className="ui-icon" />
            <span>{isGlobalPaused ? '恢复运行' : '全局急停'}</span>
          </Button>
          <RefreshButton loading={refreshing} onClick={() => void loadOverview(true)} />
        </div>
      </header>

      {banner ? (
        <StatusBanner tone={banner.tone} onDismiss={() => setBanner(null)}>
          {banner.text}
        </StatusBanner>
      ) : null}

      <div className="rsi-ap-kpi-grid" role="region" aria-label="自主投研核心指标">
        {kpis.map((item) => (
          <div key={item.key} className="rsi-ap-kpi">
            <span className="rsi-ap-kpi-label">{item.label}</span>
            <span className="rsi-ap-kpi-value" data-tone={item.tone}>
              {item.value}
            </span>
            <span className="rsi-ap-kpi-sub">{item.sub}</span>
          </div>
        ))}
      </div>

      {composerOpen ? (
        <form className="rsi-ap-composer" onSubmit={(e) => void handleCreateMandate(e)}>
          <div className="rsi-ap-field">
            <label className="rsi-ap-label" htmlFor="rsi-ap-question">
              自然语言研究课题（自动查重、交集授权并拆解 M1–M7 阶段 DAG）
            </label>
            <textarea
              id="rsi-ap-question"
              className="rsi-ap-textarea"
              placeholder="例如：复现红利低波 ETF 月频轮动策略并完成独立样本外核验与红队压力测试"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              required
            />
          </div>
          <div className="rsi-ap-composer-grid">
            <div className="rsi-ap-field">
              <label className="rsi-ap-label" htmlFor="rsi-ap-trigger">
                触发来源
              </label>
              <select
                id="rsi-ap-trigger"
                className="rsi-ap-select"
                value={triggerType}
                onChange={(e) => setTriggerType(e.target.value as TriggerType)}
              >
                {TRIGGER_TYPE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
            <div className="rsi-ap-field">
              <label className="rsi-ap-label" htmlFor="rsi-ap-cap">
                单课题预算上限（元）
              </label>
              <input
                id="rsi-ap-cap"
                className="rsi-ap-input"
                type="number"
                min={1}
                step={1}
                value={budgetYuan}
                onChange={(e) => setBudgetYuan(e.target.value)}
              />
            </div>
            <div className="rsi-ap-field">
              <label className="rsi-ap-label" htmlFor="rsi-ap-draft">
                绑定研究草稿 ID（可选）
              </label>
              <input
                id="rsi-ap-draft"
                className="rsi-ap-input"
                type="text"
                placeholder="例如 draft_..."
                value={draftBinding}
                onChange={(e) => setDraftBinding(e.target.value)}
              />
            </div>
          </div>
          <div className="rsi-ap-composer-foot">
            <span className="rsi-ap-hint">
              默认执行本地优先外发策略 B，触及预算上限、急停或 M7 最终闸门时自动停下待人工决定。
            </span>
            <div className="rsi-ap-actions">
              <Button variant="ghost" size="sm" onClick={() => setComposerOpen(false)}>
                取消
              </Button>
              <Button variant="primary" size="sm" type="submit" pending={submitting}>
                创建课题
              </Button>
            </div>
          </div>
        </form>
      ) : null}

      <div className="rsi-ap-tabs" role="tablist" aria-label="自主投研视图切换">
        {AUTOPILOT_TABS.map((tab) => {
          const count =
            tab.key === 'mandates'
              ? data.mandates.length
              : tab.key === 'team'
                ? data.team_roster.length
                : tab.key === 'ic'
                  ? data.ic_reviews.length
                  : data.budget.reservations.length;
          return (
            <button
              key={tab.key}
              type="button"
              role="tab"
              aria-selected={activeTab === tab.key}
              className="rsi-ap-tab"
              onClick={() => setActiveTab(tab.key)}
            >
              <span>{tab.label}</span>
              <span className="rsi-ap-tab-count">{count}</span>
            </button>
          );
        })}
      </div>

      {activeTab === 'mandates' ? (
        data.mandates.length === 0 ? (
          <StateView
            variant="empty"
            title="尚未发起自主研究课题"
            action={
              <Button variant="primary" size="sm" onClick={() => setComposerOpen(true)}>
                发起自主研究
              </Button>
            }
          >
            点击上方「发起自主研究」，输入自然语言研究问题即可自动拆解 M1–M7 阶段并按预算与权限边界推进。
          </StateView>
        ) : (
          <div className="rsi-ap-split">
            <ul className="rsi-ap-list" aria-label="课题列表">
              {data.mandates.map((item) => (
                <li key={item.mandate_id} className="rsi-ap-list-item">
                  <button
                    type="button"
                    className="rsi-ap-list-btn"
                    aria-current={selectedMandateId === item.mandate_id ? 'true' : undefined}
                    onClick={() => setSelectedMandateId(item.mandate_id)}
                  >
                    <div className="rsi-ap-list-top">
                      <span className="rsi-ap-list-title" data-tooltip={item.title}>
                        {item.title}
                      </span>
                      <Badge tone={statusTone(item.status)}>
                        {MANDATE_STATUS_LABELS[item.status] || item.status}
                      </Badge>
                    </div>
                    <div className="rsi-ap-list-meta">
                      <span>{TRIGGER_TYPE_OPTIONS.find((o) => o.value === item.trigger_type)?.label || item.trigger_type}</span>
                      <span className="rsi-ap-num">上限 {formatBudgetCents(item.budget_cap_cents, item.currency)}</span>
                    </div>
                  </button>
                </li>
              ))}
            </ul>

            <div className="rsi-ap-detail">
              {detailLoading && !selectedDetail ? (
                <StateView variant="loading" layout="detail" title="正在加载课题执行链" />
              ) : selectedDetail ? (
                <>
                  <div className="rsi-ap-detail-head">
                    <div className="rsi-ap-detail-heading">
                      <h3 className="rsi-ap-detail-title">{selectedDetail.title}</h3>
                      <p className="rsi-ap-detail-question">{selectedDetail.question}</p>
                      <div className="rsi-ap-list-meta">
                        <Badge tone={statusTone(selectedDetail.status)}>
                          {MANDATE_STATUS_LABELS[selectedDetail.status] || selectedDetail.status}
                        </Badge>
                        <span>已结算 {formatBudgetCents(selectedDetail.budget_spent_cents, selectedDetail.currency)}</span>
                        <span>预算上限 {formatBudgetCents(selectedDetail.budget_cap_cents, selectedDetail.currency)}</span>
                        {selectedDetail.draft_id ? (
                          <span className="rsi-ap-mono">草稿 {selectedDetail.draft_id}</span>
                        ) : null}
                      </div>
                    </div>
                    <div className="rsi-ap-actions">
                      <Button
                        variant="primary"
                        size="sm"
                        pending={advancing}
                        disabled={
                          selectedDetail.status === 'approved' ||
                          selectedDetail.status === 'rejected'
                        }
                        onClick={() => void handleAdvanceMandate(selectedDetail.mandate_id)}
                      >
                        <ShellIcon name="zap" className="ui-icon" />
                        <span>自主推进</span>
                      </Button>
                    </div>
                  </div>

                  {selectedDetail.status === 'awaiting_human_decision' && selectedDetail.decision_packet ? (
                    <div className="rsi-ap-decision-box" role="region" aria-label="待我决定闸门">
                      <div className="rsi-ap-callout" data-tone="warning">
                        <span className="rsi-ap-callout-label">
                          待我决定 · {HALT_REASON_LABELS[selectedDetail.halt_reason] || selectedDetail.halt_reason}
                        </span>
                        <p className="rsi-ap-callout-text">{selectedDetail.decision_packet.summary}</p>
                      </div>
                      <div className="rsi-ap-field">
                        <label className="rsi-ap-label" htmlFor="rsi-ap-decision-rationale">
                          裁决理由（将写入不可变决策账本，批准亦不自动启动实盘交易）
                        </label>
                        <input
                          id="rsi-ap-decision-rationale"
                          className="rsi-ap-input"
                          type="text"
                          placeholder="填写批准、暂缓、补证或拒绝依据…"
                          value={decisionRationale}
                          onChange={(e) => setDecisionRationale(e.target.value)}
                        />
                      </div>
                      <div className="rsi-ap-decision-actions">
                        <Button
                          variant="primary"
                          size="sm"
                          pending={deciding}
                          onClick={() => void handleResolveDecision(selectedDetail.mandate_id, 'approve')}
                        >
                          批准
                        </Button>
                        <Button
                          variant="secondary"
                          size="sm"
                          pending={deciding}
                          onClick={() => void handleResolveDecision(selectedDetail.mandate_id, 'defer')}
                        >
                          暂缓
                        </Button>
                        <Button
                          variant="secondary"
                          size="sm"
                          pending={deciding}
                          onClick={() => void handleResolveDecision(selectedDetail.mandate_id, 'need_evidence')}
                        >
                          退回补证
                        </Button>
                        <Button
                          variant="danger"
                          size="sm"
                          pending={deciding}
                          onClick={() => void handleResolveDecision(selectedDetail.mandate_id, 'reject')}
                        >
                          拒绝
                        </Button>
                      </div>
                    </div>
                  ) : null}

                  <div className="rsi-ap-section">
                    <h4 className="rsi-ap-section-title">M1–M7 专家分工 DAG 执行进度</h4>
                    <ol className="rsi-ap-dag">
                      {selectedDetail.tasks.map((step) => (
                        <li key={step.task_id} className="rsi-ap-dag-step">
                          <span className="rsi-ap-step-index">0{step.stage_order}</span>
                          <div className="rsi-ap-step-body">
                            <span className="rsi-ap-step-title">{step.title}</span>
                            <span className="rsi-ap-step-meta">
                              负责席位：{step.assigned_role}
                              {step.output_summary ? ` · ${step.output_summary}` : ''}
                            </span>
                          </div>
                          <div className="rsi-ap-step-right">
                            <span className="rsi-ap-num rsi-ap-step-meta">
                              {step.actual_cents > 0
                                ? formatBudgetCents(step.actual_cents, selectedDetail.currency)
                                : step.estimated_cents > 0
                                  ? `预估 ${formatBudgetCents(step.estimated_cents, selectedDetail.currency)}`
                                  : '--'}
                            </span>
                            <Badge tone={statusTone(step.status)}>
                              {STAGE_STATUS_LABELS[step.status] || step.status}
                            </Badge>
                          </div>
                        </li>
                      ))}
                    </ol>
                  </div>

                  {redTeamMemo ? (
                    <div className="rsi-ap-callout" data-tone="danger">
                      <span className="rsi-ap-callout-label">红队最强反证（Red-Team Counter-Evidence）</span>
                      <p className="rsi-ap-callout-text">{redTeamMemo.counter_evidence}</p>
                    </div>
                  ) : null}

                  {latestIc ? (
                    <div className="rsi-ap-section">
                      <h4 className="rsi-ap-section-title">
                        投委会审议记录 · 共识 {latestIc.consensus} · 强制等待人类审批
                      </h4>
                      {latestIc.minority_opinions.length > 0 ? (
                        <div className="rsi-ap-callout" data-tone="warning">
                          <span className="rsi-ap-callout-label">
                            保留的投委会少数意见（原文留存 {latestIc.minority_opinions.length} 条）
                          </span>
                          {latestIc.minority_opinions.map((m, idx) => (
                            <p key={`${latestIc.review_id}-m-${idx}`} className="rsi-ap-callout-text">
                              [{m.role_id} · {m.vote}] {m.verbatim_opinion}
                            </p>
                          ))}
                        </div>
                      ) : null}
                    </div>
                  ) : null}
                </>
              ) : null}
            </div>
          </div>
        )
      ) : null}

      {activeTab === 'team' ? (
        <div className="rsi-ap-table-scroll">
          <table className="rsi-ap-table">
            <thead>
              <tr>
                <th>研究员角色</th>
                <th>职责边界</th>
                <th>覆盖领域</th>
                <th>独立性约束</th>
              </tr>
            </thead>
            <tbody>
              {data.team_roster.map((role) => (
                <tr key={role.role_id}>
                  <td>
                    <div>{role.name_zh}</div>
                    <div className="rsi-ap-mono">{role.role_id}</div>
                  </td>
                  <td>{role.mandate}</td>
                  <td className="rsi-ap-mono">{role.coverage_domains.join(', ')}</td>
                  <td>
                    <Badge tone={role.is_independent_gate ? 'warning' : 'neutral'}>
                      {role.is_independent_gate ? '独立闸门 · 禁自审' : role.can_author ? '研究生产席' : '风控审议席'}
                    </Badge>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}

      {activeTab === 'ic' ? (
        data.ic_reviews.length === 0 ? (
          <StateView variant="empty" title="暂无投委会审议记录">
            推进任意自主课题至 M6 阶段即可自动召集投委会审议，并强制留存最强反证与少数意见。
          </StateView>
        ) : (
          <div className="rsi-ap-table-scroll">
            <table className="rsi-ap-table">
              <thead>
                <tr>
                  <th>课题编号</th>
                  <th>审议共识</th>
                  <th>最强反证</th>
                  <th>少数意见（原文）</th>
                  <th>审批属性</th>
                </tr>
              </thead>
              <tbody>
                {data.ic_reviews.map((rev) => (
                  <tr key={rev.review_id}>
                    <td className="rsi-ap-mono">{rev.mandate_id}</td>
                    <td>
                      <Badge tone={statusTone(rev.consensus)}>{rev.consensus}</Badge>
                    </td>
                    <td>{rev.red_team_objection}</td>
                    <td>
                      {rev.minority_opinions.length > 0
                        ? rev.minority_opinions.map((m) => m.verbatim_opinion).join(' / ')
                        : '--'}
                    </td>
                    <td>
                      <Badge tone="warning">需人工审批 · 禁自动开盘</Badge>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )
      ) : null}

      {activeTab === 'budget' ? (
        <div className="rsi-ap-section">
          <form className="rsi-ap-policy-form" onSubmit={(e) => void handleSavePolicy(e)}>
            <h4 className="rsi-ap-section-title">预算硬上限与外发权限配置</h4>
            <div className="rsi-ap-composer-grid">
              <div className="rsi-ap-field">
                <label className="rsi-ap-label" htmlFor="rsi-ap-monthly">
                  月度预算上限（元）
                </label>
                <input
                  id="rsi-ap-monthly"
                  className="rsi-ap-input"
                  type="number"
                  min={1}
                  value={monthlyYuan}
                  onChange={(e) => setMonthlyYuan(e.target.value)}
                />
              </div>
              <div className="rsi-ap-field">
                <label className="rsi-ap-label" htmlFor="rsi-ap-project">
                  单课题预算上限（元）
                </label>
                <input
                  id="rsi-ap-project"
                  className="rsi-ap-input"
                  type="number"
                  min={1}
                  value={projectYuan}
                  onChange={(e) => setProjectYuan(e.target.value)}
                />
              </div>
              <div className="rsi-ap-field">
                <label className="rsi-ap-label" htmlFor="rsi-ap-single">
                  单次运行上限（元）
                </label>
                <input
                  id="rsi-ap-single"
                  className="rsi-ap-input"
                  type="number"
                  min={1}
                  value={singleYuan}
                  onChange={(e) => setSingleYuan(e.target.value)}
                />
              </div>
              <div className="rsi-ap-field">
                <label className="rsi-ap-label" htmlFor="rsi-ap-egress">
                  数据外发策略
                </label>
                <select
                  id="rsi-ap-egress"
                  className="rsi-ap-select"
                  value={egressPolicy}
                  onChange={(e) => setEgressPolicy(e.target.value as CloudEgressPolicy)}
                >
                  <option value="A">A · 严格离线禁止外发</option>
                  <option value="B">B · 本地优先（默认）</option>
                  <option value="C">C · 允许脱敏外发</option>
                </select>
              </div>
            </div>
            <div className="rsi-ap-composer-foot">
              <span className="rsi-ap-hint">
                子任务严格遵守权限交集规则，不可放大父级权限；未知费用自动暂停等待人工确认。
              </span>
              <Button variant="primary" size="sm" type="submit" pending={policySaving}>
                保存策略
              </Button>
            </div>
          </form>

          <h4 className="rsi-ap-section-title">费用预留与幂等结算流水</h4>
          {data.budget.reservations.length === 0 ? (
            <StateView variant="empty" title="暂无费用预留流水">
              自主推进课题阶段时将自动执行原子预留与按 settlement_id 幂等结算。
            </StateView>
          ) : (
            <div className="rsi-ap-table-scroll">
              <table className="rsi-ap-table">
                <thead>
                  <tr>
                    <th>课题 / 阶段</th>
                    <th>状态</th>
                    <th className="is-num">预留上界</th>
                    <th className="is-num">实际结算</th>
                    <th>结算回执</th>
                  </tr>
                </thead>
                <tbody>
                  {data.budget.reservations.map((res) => (
                    <tr key={res.reservation_id}>
                      <td>
                        <div className="rsi-ap-mono">{res.mandate_id || '--'}</div>
                        <div className="rsi-ap-hint">{res.step_key}</div>
                      </td>
                      <td>
                        <Badge tone={res.status === 'settled' ? 'success' : res.status === 'released' ? 'neutral' : 'warning'}>
                          {res.status}
                        </Badge>
                      </td>
                      <td className="is-num">{formatBudgetCents(res.estimated_cents, res.currency)}</td>
                      <td className="is-num">
                        {res.actual_cents !== null ? formatBudgetCents(res.actual_cents, res.currency) : '--'}
                      </td>
                      <td className="rsi-ap-mono">{res.settlement_id || '--'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      ) : null}
    </section>
  );
}

export default AutopilotResearchHub;
