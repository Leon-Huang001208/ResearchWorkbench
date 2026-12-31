import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import { Badge, Button, RefreshButton, StateView, StatusBanner, type Tone } from '../components';
import { ShellIcon } from '../icons';
import '../styles/rsi600-personal-exam.css';

export type PersonalExamTabKey = 'handbook' | 'exams' | 'memory' | 'templates';
export type HandbookLayer = 'hard_red_line' | 'scenario_playbook' | 'pre_check_rule' | 'case_lesson';
export type HandbookStage = 'screening' | 'research' | 'valuation' | 'pre_decision' | 'review';
export type MemoryOriginType =
  | 'user_verbatim'
  | 'ai_inference'
  | 'fact'
  | 'method'
  | 'experiment'
  | 'failure';
export type MemoryConfirmationStatus = 'pending_user_confirm' | 'confirmed' | 'rejected' | 'revoked';
export type ExamPool = 'fixed_regression' | 'independent_unseen' | 'future_forecast';

export interface HandbookRuleItem {
  rule_id: string;
  layer: HandbookLayer;
  title: string;
  description: string;
  applicability_tags: HandbookStage[];
  condition: Record<string, unknown>;
  action_guidance: string;
  severity: string;
  waivable: boolean;
  status: string;
  version: number;
}

export interface HandbookEvaluationResult {
  audit_id: string;
  stage: HandbookStage;
  target_scope: string;
  blocked: boolean;
  decision: 'blocked' | 'warning' | 'pass';
  matched_count: number;
  hard_blocks: Array<{ rule_id: string; title: string; reason: string; action_guidance: string }>;
  warnings: Array<{ rule_id: string; title: string; reason: string; action_guidance: string }>;
  waived_rules: Array<{
    rule_id: string;
    title: string;
    reason: string;
    exception_id: string;
    expires_at: string;
  }>;
  advisories: Array<{ rule_id: string; title: string; reason: string; action_guidance: string }>;
  evaluated_at: string;
}

export interface MemoryDerivationItem {
  derivation_id: string;
  artifact_type: string;
  artifact_id: string;
  artifact_title: string;
  status: 'active' | 'revocation_required' | 'invalidated';
}

export interface MemoryVaultItem {
  memory_id: string;
  origin_type: MemoryOriginType;
  title: string;
  content: string;
  source_ref: string;
  tags: string[];
  confirmation_status: MemoryConfirmationStatus;
  active_for_injection: boolean;
  permanently_revoked: boolean;
  version: number;
  revocation_reason: string;
  derivations: MemoryDerivationItem[];
  derivation_count: number;
  active_derivation_count: number;
  revocation_required_count: number;
  updated_at: string;
}

export interface ExamQuestionItem {
  question_id: string;
  pool: ExamPool;
  source_cluster_id: string;
  title: string;
  prompt: string;
  expected_fields: Array<{
    name: string;
    expected: unknown;
    tolerance?: number;
    tolerance_mode?: string;
    critical?: boolean;
  }>;
  is_critical: boolean;
  exposed_to_tuning: boolean;
  exposed_reason: string;
  eligible_for_unseen: boolean;
}

export interface BlindSlotMetrics {
  slot: string;
  total_questions: number;
  passed_count: number;
  failed_count: number;
  accuracy: number | null;
  mean_field_score: number | null;
  critical_error_count: number;
  total_cost_usd: number;
}

export interface BlindEvalRunItem {
  run_id: string;
  pool: ExamPool;
  baseline_version: string;
  candidate_version: string;
  included_count: number;
  excluded_exposed_count: number;
  excluded_exposed_question_ids: string[];
  cluster_count: number;
  blind_slots: {
    blind_slot_A: BlindSlotMetrics;
    blind_slot_B: BlindSlotMetrics;
  };
  metrics: {
    baseline: BlindSlotMetrics;
    candidate: BlindSlotMetrics;
    accuracy_delta: number | null;
    cost_delta_usd: number;
  };
  critical_regressions: Array<{ question_id: string; title: string; candidate_first_error_field: string | null }>;
  promotion_blocked: boolean;
  promotion_block_reasons: string[];
  created_at: string;
}

export interface WorkflowInputSpec {
  name: string;
  type: string;
  required: boolean;
  description?: string;
}

export interface WorkflowStepSpec {
  step_id: string;
  title: string;
  depends_on: string[];
  required_inputs: string[];
  outputs: string[];
  estimated_cost_usd: number;
  estimated_tokens: number;
  side_effect?: boolean;
}

export interface WorkflowTemplateItem {
  template_id: string;
  name: string;
  description: string;
  source_mode: string;
  fixed_rules: string[];
  per_run_inputs: WorkflowInputSpec[];
  open_ambiguities: string[];
  steps: WorkflowStepSpec[];
  step_count: number;
  version: number;
  branch_name: string;
  parent_template_id: string | null;
}

export interface DryRunStageResult {
  stage: 'schema_dependency_check' | 'boundary_simulation' | 'snapshot_replay';
  passed: boolean;
  dependency_errors?: string[];
  missing_inputs?: string[];
  type_errors?: string[];
  unresolved_ambiguities?: string[];
  boundary_errors?: string[];
  boundary_warnings?: string[];
  suppressed_side_effects?: string[];
  estimated_total_cost_usd?: number;
  estimated_total_tokens?: number;
  live_side_effects_executed?: boolean;
  replayed_steps?: number;
  trace?: Array<{
    step_id: string;
    title: string;
    status: string;
    estimated_cost_usd: number;
    side_effect_suppressed: boolean;
  }>;
}

export interface DryRunResult {
  dry_run_id: string;
  template_id: string;
  template_name?: string;
  template_version: number;
  passed: boolean;
  live_side_effects_executed: boolean;
  estimated_total_cost_usd: number;
  estimated_total_tokens?: number;
  missing_inputs?: string[];
  dependency_errors?: string[];
  stages: DryRunStageResult[];
  executed_at: string;
}

export interface PersonalExamOverviewData {
  kpis: {
    hard_red_line_count: number;
    confirmed_memory_count: number;
    independent_unseen_unexposed: number;
    workflow_template_count: number;
  };
  handbook: {
    total_active_rules: number;
    hard_red_line_count: number;
    active_exceptions_count: number;
    evaluation_count: number;
    blocked_evaluation_count: number;
  };
  memory: {
    total_memories: number;
    confirmed_count: number;
    pending_count: number;
    revoked_count: number;
    revocation_required_derivations: number;
  };
  exams: {
    total_questions: number;
    independent_unseen_unexposed: number;
    exposed_retired_count: number;
    cluster_count: number;
    total_blind_runs: number;
    blocked_runs_count: number;
  };
  templates: {
    total_templates: number;
    branched_templates: number;
    total_open_ambiguities: number;
    total_dry_runs: number;
    passed_dry_runs: number;
  };
}

export interface PersonalExamKpiItem {
  key: 'hard_red_lines' | 'confirmed_memories' | 'unseen_questions' | 'workflow_templates';
  label: string;
  value: string;
  sub: string;
}

export interface PersonalExamHubProps {
  accountId?: string;
  initialTab?: PersonalExamTabKey;
  fetchJson?: <T>(path: string, init?: RequestInit) => Promise<T>;
}

export const PERSONAL_EXAM_API_BASE = '/api/research/rsi-personal';
export const PERSONAL_EXAM_API_OVERVIEW = `${PERSONAL_EXAM_API_BASE}/overview`;
export const PERSONAL_EXAM_API_HANDBOOK = `${PERSONAL_EXAM_API_BASE}/handbook`;
export const PERSONAL_EXAM_API_HANDBOOK_RULES = `${PERSONAL_EXAM_API_BASE}/handbook/rules`;
export const PERSONAL_EXAM_API_HANDBOOK_EVAL = `${PERSONAL_EXAM_API_BASE}/handbook/evaluate`;
export const PERSONAL_EXAM_API_MEMORY = `${PERSONAL_EXAM_API_BASE}/memory`;
export const PERSONAL_EXAM_API_EXAMS = `${PERSONAL_EXAM_API_BASE}/exams`;
export const PERSONAL_EXAM_API_EXAMS_QUESTIONS = `${PERSONAL_EXAM_API_BASE}/exams/questions`;
export const PERSONAL_EXAM_API_EXAMS_BLIND_EVAL = `${PERSONAL_EXAM_API_BASE}/exams/blind-eval`;
export const PERSONAL_EXAM_API_TEMPLATES = `${PERSONAL_EXAM_API_BASE}/templates`;

export const PERSONAL_EXAM_TABS: readonly { key: PersonalExamTabKey; label: string }[] = [
  { key: 'handbook', label: '个人投资手册' },
  { key: 'exams', label: 'AI 独立盲评考场' },
  { key: 'memory', label: '可撤销长期记忆' },
  { key: 'templates', label: '个人流程模板' },
];

export const HANDBOOK_LAYER_LABELS: Record<HandbookLayer, string> = {
  hard_red_line: '硬红线',
  scenario_playbook: '情景剧本',
  pre_check_rule: '决策前检查',
  case_lesson: '案例教训',
};

export const HANDBOOK_LAYER_TONES: Record<HandbookLayer, Tone> = {
  hard_red_line: 'danger',
  pre_check_rule: 'warning',
  scenario_playbook: 'info',
  case_lesson: 'neutral',
};

export const HANDBOOK_STAGE_LABELS: Record<HandbookStage, string> = {
  screening: '初筛',
  research: '深度研究',
  valuation: '估值建模',
  pre_decision: '决策前',
  review: '复盘',
};

export const MEMORY_ORIGIN_LABELS: Record<MemoryOriginType, string> = {
  user_verbatim: '用户原话',
  ai_inference: 'AI 推断',
  fact: '事实',
  method: '方法',
  experiment: '实验',
  failure: '失败教训',
};

export const MEMORY_STATUS_LABELS: Record<MemoryConfirmationStatus, string> = {
  pending_user_confirm: '待用户确认',
  confirmed: '已确认',
  rejected: '已拒绝',
  revoked: '已撤销',
};

export const MEMORY_STATUS_TONES: Record<MemoryConfirmationStatus, Tone> = {
  pending_user_confirm: 'warning',
  confirmed: 'success',
  rejected: 'neutral',
  revoked: 'danger',
};

export const EXAM_POOL_LABELS: Record<ExamPool, string> = {
  fixed_regression: '固定回归',
  independent_unseen: '独立新题',
  future_forecast: '未来预测',
};

export const DRY_RUN_STAGE_LABELS: Record<DryRunStageResult['stage'], string> = {
  schema_dependency_check: '1. Schema 与依赖校验',
  boundary_simulation: '2. 边界模拟与成本估算',
  snapshot_replay: '3. 快照无副作用回放',
};

export function formatCountMetric(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  return Math.trunc(value).toLocaleString('en-US');
}

export function formatAccuracyPct(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  return `${(value * 100).toFixed(1)}%`;
}

export function formatUsdMetric(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '--';
  return `$${value.toFixed(4)}`;
}

export function memoryActionPath(memoryId: string, action: 'confirm' | 'revoke'): string {
  return `${PERSONAL_EXAM_API_MEMORY}/${encodeURIComponent(memoryId)}/${action}`;
}

export function examExposePath(questionId: string): string {
  return `${PERSONAL_EXAM_API_EXAMS_QUESTIONS}/${encodeURIComponent(questionId)}/mark-exposed`;
}

export function templateDryRunPath(templateId: string): string {
  return `${PERSONAL_EXAM_API_TEMPLATES}/${encodeURIComponent(templateId)}/dry-run`;
}

export function emptyOverviewData(): PersonalExamOverviewData {
  return {
    kpis: {
      hard_red_line_count: 0,
      confirmed_memory_count: 0,
      independent_unseen_unexposed: 0,
      workflow_template_count: 0,
    },
    handbook: {
      total_active_rules: 0,
      hard_red_line_count: 0,
      active_exceptions_count: 0,
      evaluation_count: 0,
      blocked_evaluation_count: 0,
    },
    memory: {
      total_memories: 0,
      confirmed_count: 0,
      pending_count: 0,
      revoked_count: 0,
      revocation_required_derivations: 0,
    },
    exams: {
      total_questions: 0,
      independent_unseen_unexposed: 0,
      exposed_retired_count: 0,
      cluster_count: 0,
      total_blind_runs: 0,
      blocked_runs_count: 0,
    },
    templates: {
      total_templates: 0,
      branched_templates: 0,
      total_open_ambiguities: 0,
      total_dry_runs: 0,
      passed_dry_runs: 0,
    },
  };
}

export function normalizeOverviewPayload(raw: unknown): PersonalExamOverviewData {
  const base = emptyOverviewData();
  if (!raw || typeof raw !== 'object') return base;
  const obj = raw as Record<string, unknown>;
  const kpis = (obj.kpis && typeof obj.kpis === 'object' ? obj.kpis : {}) as Record<string, unknown>;
  const hb = (obj.handbook && typeof obj.handbook === 'object' ? obj.handbook : {}) as Record<string, unknown>;
  const mem = (obj.memory && typeof obj.memory === 'object' ? obj.memory : {}) as Record<string, unknown>;
  const ex = (obj.exams && typeof obj.exams === 'object' ? obj.exams : {}) as Record<string, unknown>;
  const tpl = (obj.templates && typeof obj.templates === 'object' ? obj.templates : {}) as Record<string, unknown>;
  const num = (v: unknown) => (typeof v === 'number' && Number.isFinite(v) ? v : 0);

  return {
    kpis: {
      hard_red_line_count: num(kpis.hard_red_line_count ?? hb.hard_red_line_count),
      confirmed_memory_count: num(kpis.confirmed_memory_count ?? mem.confirmed_count),
      independent_unseen_unexposed: num(
        kpis.independent_unseen_unexposed ?? ex.independent_unseen_unexposed,
      ),
      workflow_template_count: num(kpis.workflow_template_count ?? tpl.total_templates),
    },
    handbook: {
      total_active_rules: num(hb.total_active_rules),
      hard_red_line_count: num(hb.hard_red_line_count),
      active_exceptions_count: num(hb.active_exceptions_count),
      evaluation_count: num(hb.evaluation_count),
      blocked_evaluation_count: num(hb.blocked_evaluation_count),
    },
    memory: {
      total_memories: num(mem.total_memories),
      confirmed_count: num(mem.confirmed_count),
      pending_count: num(mem.pending_count),
      revoked_count: num(mem.revoked_count),
      revocation_required_derivations: num(mem.revocation_required_derivations),
    },
    exams: {
      total_questions: num(ex.total_questions),
      independent_unseen_unexposed: num(ex.independent_unseen_unexposed),
      exposed_retired_count: num(ex.exposed_retired_count),
      cluster_count: num(ex.cluster_count),
      total_blind_runs: num(ex.total_blind_runs),
      blocked_runs_count: num(ex.blocked_runs_count),
    },
    templates: {
      total_templates: num(tpl.total_templates),
      branched_templates: num(tpl.branched_templates),
      total_open_ambiguities: num(tpl.total_open_ambiguities),
      total_dry_runs: num(tpl.total_dry_runs),
      passed_dry_runs: num(tpl.passed_dry_runs),
    },
  };
}

export function buildPersonalExamKpis(overview: PersonalExamOverviewData): PersonalExamKpiItem[] {
  return [
    {
      key: 'hard_red_lines',
      label: '手册硬红线',
      value: formatCountMetric(overview.kpis.hard_red_line_count),
      sub: `生效规则 ${formatCountMetric(overview.handbook.total_active_rules)} · 拦截 ${formatCountMetric(overview.handbook.blocked_evaluation_count)}`,
    },
    {
      key: 'confirmed_memories',
      label: '已确认记忆',
      value: formatCountMetric(overview.kpis.confirmed_memory_count),
      sub: `待确认 ${formatCountMetric(overview.memory.pending_count)} · 衍生撤销 ${formatCountMetric(overview.memory.revocation_required_derivations)}`,
    },
    {
      key: 'unseen_questions',
      label: '独立盲评新题',
      value: formatCountMetric(overview.kpis.independent_unseen_unexposed),
      sub: `已暴露剔除 ${formatCountMetric(overview.exams.exposed_retired_count)} · 阻断晋级 ${formatCountMetric(overview.exams.blocked_runs_count)}`,
    },
    {
      key: 'workflow_templates',
      label: '个人流程模板',
      value: formatCountMetric(overview.kpis.workflow_template_count),
      sub: `Dry-Run 通过 ${formatCountMetric(overview.templates.passed_dry_runs)} / ${formatCountMetric(overview.templates.total_dry_runs)}`,
    },
  ];
}

export function summarizeBlindRunVerdict(run: BlindEvalRunItem): { label: string; tone: Tone } {
  if (run.promotion_blocked) {
    if (run.critical_regressions.length > 0) {
      return { label: `已拦截·严重回退 ${run.critical_regressions.length}`, tone: 'danger' };
    }
    return { label: '已拦截·未达放行门禁', tone: 'danger' };
  }
  return { label: '盲评通过·允许晋级', tone: 'success' };
}

export function parseJsonObjectInput(
  raw: string,
): { ok: true; value: Record<string, unknown> } | { ok: false; error: string } {
  const trimmed = raw.trim();
  if (!trimmed) return { ok: true, value: {} };
  try {
    const parsed: unknown = JSON.parse(trimmed);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      return { ok: false, error: '请输入合法的 JSON 对象（例如 {"leverage_ratio": 0.72}）' };
    }
    return { ok: true, value: parsed as Record<string, unknown> };
  } catch {
    return { ok: false, error: 'JSON 语法错误，请检查引号与逗号' };
  }
}

async function defaultFetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    credentials: 'same-origin',
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers ?? {}),
    },
    ...init,
  });
  const text = await res.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = { detail: text };
    }
  }
  if (!res.ok) {
    const detail =
      data && typeof data === 'object' && 'detail' in data && typeof (data as { detail: unknown }).detail === 'string'
        ? (data as { detail: string }).detail
        : `请求失败 (${res.status})`;
    throw new Error(detail);
  }
  return data as T;
}

export function PersonalExamHub({
  accountId,
  initialTab = 'handbook',
  fetchJson,
}: PersonalExamHubProps) {
  const requestJson = fetchJson ?? defaultFetchJson;

  const [activeTab, setActiveTab] = useState<PersonalExamTabKey>(initialTab);
  const [loading, setLoading] = useState<boolean>(true);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [noticeMsg, setNoticeMsg] = useState<string | null>(null);

  const [overview, setOverview] = useState<PersonalExamOverviewData>(emptyOverviewData);
  const [rules, setRules] = useState<HandbookRuleItem[]>([]);
  const [memories, setMemories] = useState<MemoryVaultItem[]>([]);
  const [questions, setQuestions] = useState<ExamQuestionItem[]>([]);
  const [blindRuns, setBlindRuns] = useState<BlindEvalRunItem[]>([]);
  const [templates, setTemplates] = useState<WorkflowTemplateItem[]>([]);
  const [dryRuns, setDryRuns] = useState<DryRunResult[]>([]);

  // Handbook rule creation & pre-check tester state
  const [ruleLayer, setRuleLayer] = useState<HandbookLayer>('hard_red_line');
  const [ruleTitle, setRuleTitle] = useState<string>('');
  const [ruleStage, setRuleStage] = useState<HandbookStage>('pre_decision');
  const [ruleCondField, setRuleCondField] = useState<string>('leverage_ratio');
  const [ruleCondOp, setRuleCondOp] = useState<string>('gt');
  const [ruleCondThreshold, setRuleCondThreshold] = useState<string>('0.6');
  const [ruleGuidance, setRuleGuidance] = useState<string>('');
  const [evalStage, setEvalStage] = useState<HandbookStage>('pre_decision');
  const [evalScope, setEvalScope] = useState<string>('600519.SH');
  const [evalContextText, setEvalContextText] = useState<string>('{"leverage_ratio": 0.72}');
  const [evalResult, setEvalResult] = useState<HandbookEvaluationResult | null>(null);
  const [submitting, setSubmitting] = useState<boolean>(false);

  // Memory creation state
  const [memOrigin, setMemOrigin] = useState<MemoryOriginType>('ai_inference');
  const [memTitle, setMemTitle] = useState<string>('');
  const [memContent, setMemContent] = useState<string>('');

  // Exam question & blind eval state
  const [qPool, setQPool] = useState<ExamPool>('independent_unseen');
  const [qCluster, setQCluster] = useState<string>('cluster-q4-earnings');
  const [qTitle, setQTitle] = useState<string>('');
  const [qPrompt, setQPrompt] = useState<string>('');
  const [qExpectedJson, setQExpectedJson] = useState<string>(
    '[{"name":"revenue","expected":1250,"tolerance":5,"critical":true}]',
  );
  const [qCritical, setQCritical] = useState<boolean>(true);
  const [baselineVer, setBaselineVer] = useState<string>('v1.0-baseline');
  const [candidateVer, setCandidateVer] = useState<string>('v1.1-candidate');
  const [blindSubmissionsJson, setBlindSubmissionsJson] = useState<string>('[]');

  // Workflow template & dry-run state
  const [tplName, setTplName] = useState<string>('');
  const [tplNlSpec, setTplNlSpec] = useState<string>(
    '必须核验最新财报口径\n1. 拉取 {symbol} 近五年财务指标\n2. 对比行业估值分位\n是否需要纳入港股可比公司？',
  );
  const [dryRunInputsJson, setDryRunInputsJson] = useState<string>('{"symbol":"600519.SH"}');
  const [latestDryRun, setLatestDryRun] = useState<DryRunResult | null>(null);

  const loadAll = useCallback(
    async (silent: boolean) => {
      if (silent) {
        setRefreshing(true);
      } else {
        setLoading(true);
      }
      setErrorMsg(null);
      try {
        const [ovRaw, hbRaw, memRaw, exRaw, tplRaw] = await Promise.all([
          requestJson<unknown>(PERSONAL_EXAM_API_OVERVIEW),
          requestJson<{ rules?: HandbookRuleItem[] }>(PERSONAL_EXAM_API_HANDBOOK),
          requestJson<{ items?: MemoryVaultItem[] }>(PERSONAL_EXAM_API_MEMORY),
          requestJson<{ questions?: ExamQuestionItem[]; runs?: BlindEvalRunItem[] }>(
            PERSONAL_EXAM_API_EXAMS,
          ),
          requestJson<{ templates?: WorkflowTemplateItem[]; dry_runs?: DryRunResult[] }>(
            PERSONAL_EXAM_API_TEMPLATES,
          ),
        ]);
        setOverview(normalizeOverviewPayload(ovRaw));
        setRules(Array.isArray(hbRaw?.rules) ? hbRaw.rules : []);
        setMemories(Array.isArray(memRaw?.items) ? memRaw.items : []);
        setQuestions(Array.isArray(exRaw?.questions) ? exRaw.questions : []);
        setBlindRuns(Array.isArray(exRaw?.runs) ? exRaw.runs : []);
        setTemplates(Array.isArray(tplRaw?.templates) ? tplRaw.templates : []);
        const fetchedDryRuns = Array.isArray(tplRaw?.dry_runs) ? tplRaw.dry_runs : [];
        setDryRuns(fetchedDryRuns);
        if (fetchedDryRuns.length > 0) {
          setLatestDryRun((prev) => prev ?? fetchedDryRuns[0]);
        }
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : '加载个人体系与盲评考场失败');
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [requestJson],
  );

  useEffect(() => {
    void loadAll(false);
  }, [loadAll, accountId]);

  const kpis = useMemo(() => buildPersonalExamKpis(overview), [overview]);

  const tabCounts: Record<PersonalExamTabKey, number> = useMemo(
    () => ({
      handbook: rules.length,
      exams: questions.length,
      memory: memories.length,
      templates: templates.length,
    }),
    [rules.length, questions.length, memories.length, templates.length],
  );

  const handleCreateRule = async (e: FormEvent) => {
    e.preventDefault();
    if (!ruleTitle.trim()) return;
    setSubmitting(true);
    setErrorMsg(null);
    setNoticeMsg(null);
    try {
      const numericVal = Number(ruleCondThreshold);
      const condition =
        ruleCondField.trim() && Number.isFinite(numericVal)
          ? { field: ruleCondField.trim(), op: ruleCondOp, threshold: numericVal }
          : {};
      await requestJson(PERSONAL_EXAM_API_HANDBOOK_RULES, {
        method: 'POST',
        body: JSON.stringify({
          layer: ruleLayer,
          title: ruleTitle.trim(),
          applicability_tags: [ruleStage],
          condition,
          action_guidance: ruleGuidance.trim(),
        }),
      });
      setRuleTitle('');
      setRuleGuidance('');
      setNoticeMsg('手册规则已入库并写入版本历史');
      await loadAll(true);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '创建手册规则失败');
    } finally {
      setSubmitting(false);
    }
  };

  const handleEvaluateHandbook = async (e: FormEvent) => {
    e.preventDefault();
    const parsed = parseJsonObjectInput(evalContextText);
    if (!parsed.ok) {
      setErrorMsg(parsed.error);
      return;
    }
    setSubmitting(true);
    setErrorMsg(null);
    try {
      const res = await requestJson<{ evaluation: HandbookEvaluationResult }>(
        PERSONAL_EXAM_API_HANDBOOK_EVAL,
        {
          method: 'POST',
          body: JSON.stringify({
            stage: evalStage,
            target_scope: evalScope.trim(),
            context: parsed.value,
          }),
        },
      );
      setEvalResult(res.evaluation);
      await loadAll(true);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '手册预检失败');
    } finally {
      setSubmitting(false);
    }
  };

  const handleCreateMemory = async (e: FormEvent) => {
    e.preventDefault();
    if (!memTitle.trim() || !memContent.trim()) return;
    setSubmitting(true);
    setErrorMsg(null);
    setNoticeMsg(null);
    try {
      await requestJson(PERSONAL_EXAM_API_MEMORY, {
        method: 'POST',
        body: JSON.stringify({
          origin_type: memOrigin,
          title: memTitle.trim(),
          content: memContent.trim(),
        }),
      });
      setMemTitle('');
      setMemContent('');
      setNoticeMsg(
        memOrigin === 'ai_inference'
          ? '已登记为待确认 AI 推断（未确认前绝不注入活跃偏好）'
          : '记忆条目已创建，等待确认后生效',
      );
      await loadAll(true);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '创建记忆失败');
    } finally {
      setSubmitting(false);
    }
  };

  const handleConfirmMemory = async (memoryId: string) => {
    setSubmitting(true);
    setErrorMsg(null);
    setNoticeMsg(null);
    try {
      await requestJson(memoryActionPath(memoryId, 'confirm'), {
        method: 'POST',
        body: JSON.stringify({ note: 'confirmed_in_workspace' }),
      });
      setNoticeMsg('记忆已确认，现已允许进入活跃偏好');
      await loadAll(true);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '确认记忆失败');
    } finally {
      setSubmitting(false);
    }
  };

  const handleRevokeMemory = async (memoryId: string) => {
    setSubmitting(true);
    setErrorMsg(null);
    setNoticeMsg(null);
    try {
      const res = await requestJson<{ item: MemoryVaultItem & { propagated_count?: number } }>(
        memoryActionPath(memoryId, 'revoke'),
        {
          method: 'POST',
          body: JSON.stringify({ reason: 'user_revoked_in_hub' }),
        },
      );
      const count = res?.item?.propagated_count ?? 0;
      setNoticeMsg(`记忆已永久撤销，并已向 ${count} 项下游衍生摘要传播撤销标记`);
      await loadAll(true);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '撤销记忆失败');
    } finally {
      setSubmitting(false);
    }
  };

  const handleCreateQuestion = async (e: FormEvent) => {
    e.preventDefault();
    if (!qTitle.trim() || !qPrompt.trim()) return;
    let parsedFields: unknown;
    try {
      parsedFields = JSON.parse(qExpectedJson);
    } catch {
      setErrorMsg('期望字段 JSON 格式有误');
      return;
    }
    setSubmitting(true);
    setErrorMsg(null);
    setNoticeMsg(null);
    try {
      await requestJson(PERSONAL_EXAM_API_EXAMS_QUESTIONS, {
        method: 'POST',
        body: JSON.stringify({
          pool: qPool,
          source_cluster_id: qCluster.trim(),
          title: qTitle.trim(),
          prompt: qPrompt.trim(),
          expected_fields: parsedFields,
          is_critical: qCritical,
        }),
      });
      setQTitle('');
      setQPrompt('');
      setNoticeMsg('考题已录入独立题库池');
      await loadAll(true);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '创建考题失败');
    } finally {
      setSubmitting(false);
    }
  };

  const handleMarkExposed = async (questionId: string) => {
    setSubmitting(true);
    setErrorMsg(null);
    setNoticeMsg(null);
    try {
      await requestJson(examExposePath(questionId), {
        method: 'POST',
        body: JSON.stringify({ reason: 'marked_exposed_in_ui' }),
      });
      setNoticeMsg('已标记为暴露给调优，独立新题计分将自动剔除该题');
      await loadAll(true);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '标记暴露失败');
    } finally {
      setSubmitting(false);
    }
  };

  const handleRunBlindEval = async (e: FormEvent) => {
    e.preventDefault();
    let parsedSubs: unknown;
    try {
      parsedSubs = JSON.parse(blindSubmissionsJson);
    } catch {
      setErrorMsg('盲评提交 JSON 格式错误');
      return;
    }
    setSubmitting(true);
    setErrorMsg(null);
    setNoticeMsg(null);
    try {
      await requestJson(PERSONAL_EXAM_API_EXAMS_BLIND_EVAL, {
        method: 'POST',
        body: JSON.stringify({
          baseline_version: baselineVer.trim(),
          candidate_version: candidateVer.trim(),
          submissions: parsedSubs,
          pool: 'independent_unseen',
        }),
      });
      setNoticeMsg('盲评成对评测已完成，结果已入库');
      await loadAll(true);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '执行盲评失败');
    } finally {
      setSubmitting(false);
    }
  };

  const handleCreateTemplate = async (e: FormEvent) => {
    e.preventDefault();
    if (!tplName.trim()) return;
    setSubmitting(true);
    setErrorMsg(null);
    setNoticeMsg(null);
    try {
      await requestJson(PERSONAL_EXAM_API_TEMPLATES, {
        method: 'POST',
        body: JSON.stringify({
          name: tplName.trim(),
          natural_language_spec: tplNlSpec.trim(),
        }),
      });
      setTplName('');
      setNoticeMsg('个人流程模板已解析为固定规则、每次输入与待澄清歧义');
      await loadAll(true);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '创建流程模板失败');
    } finally {
      setSubmitting(false);
    }
  };

  const handleDryRun = async (templateId: string) => {
    const parsed = parseJsonObjectInput(dryRunInputsJson);
    if (!parsed.ok) {
      setErrorMsg(parsed.error);
      return;
    }
    setSubmitting(true);
    setErrorMsg(null);
    setNoticeMsg(null);
    try {
      const res = await requestJson<{ dry_run: DryRunResult }>(templateDryRunPath(templateId), {
        method: 'POST',
        body: JSON.stringify({ sample_inputs: parsed.value, snapshot_data: {} }),
      });
      setLatestDryRun(res.dry_run);
      setNoticeMsg('3 阶段 Dry-Run 已完成（零实时外部副作用）');
      await loadAll(true);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '执行 Dry-Run 失败');
    } finally {
      setSubmitting(false);
    }
  };

  if (loading && rules.length === 0 && memories.length === 0 && questions.length === 0 && templates.length === 0) {
    return (
      <section className="rsi-pe-hub" aria-label="个人投资体系与 AI 盲评中心">
        <StateView variant="loading" layout="table" title="正在加载个人投资体系与 AI 盲评中心" />
      </section>
    );
  }

  return (
    <section className="rsi-pe-hub" aria-label="个人投资体系与 AI 盲评中心">
      <header className="rsi-pe-head">
        <div className="rsi-pe-title-group">
          <h2 className="rsi-pe-title">个人投资体系与 AI 独立盲评中心</h2>
          <p className="rsi-pe-subtitle">
            硬红线决策前拦截 · 独立题库防泄露盲评 · 可撤销记忆与衍生传播 · 3 阶段零副作用流程试跑
          </p>
        </div>
        <div className="rsi-pe-actions">
          <RefreshButton loading={refreshing} onClick={() => void loadAll(true)} />
        </div>
      </header>

      {errorMsg && (
        <StatusBanner tone="danger" onDismiss={() => setErrorMsg(null)}>
          {errorMsg}
        </StatusBanner>
      )}
      {noticeMsg && (
        <StatusBanner tone="success" onDismiss={() => setNoticeMsg(null)}>
          {noticeMsg}
        </StatusBanner>
      )}

      <div className="rsi-pe-kpi-grid" role="region" aria-label="核心指标">
        {kpis.map((item) => (
          <div key={item.key} className="rsi-pe-kpi">
            <span className="rsi-pe-kpi-label">{item.label}</span>
            <span className="rsi-pe-kpi-value">{item.value}</span>
            <span className="rsi-pe-kpi-sub">{item.sub}</span>
          </div>
        ))}
      </div>

      <nav className="rsi-pe-tabs" role="tablist" aria-label="个人体系与盲评分区">
        {PERSONAL_EXAM_TABS.map((tab) => {
          const active = activeTab === tab.key;
          return (
            <button
              key={tab.key}
              type="button"
              role="tab"
              aria-selected={active}
              className="rsi-pe-tab"
              onClick={() => setActiveTab(tab.key)}
            >
              <span>{tab.label}</span>
              <span className="rsi-pe-tab-count">{tabCounts[tab.key]}</span>
            </button>
          );
        })}
      </nav>

      {/* ── Tab 1: Personal Investment Handbook ─────────────────────────────── */}
      {activeTab === 'handbook' && (
        <div className="rsi-pe-section" role="tabpanel" aria-label="个人投资手册">
          <div className="rsi-pe-block">
            <div className="rsi-pe-block-head">
              <h3 className="rsi-pe-block-title">决策前规则预检测试</h3>
              <span className="rsi-pe-block-meta">硬红线触发立即阻断且永不自动放松；仅非硬红线允许限时定向例外</span>
            </div>
            <form className="rsi-pe-form-grid" onSubmit={handleEvaluateHandbook}>
              <label className="rsi-pe-field">
                <span className="rsi-pe-label">适用阶段</span>
                <select
                  className="rsi-pe-select"
                  value={evalStage}
                  onChange={(e) => setEvalStage(e.target.value as HandbookStage)}
                >
                  {(Object.keys(HANDBOOK_STAGE_LABELS) as HandbookStage[]).map((st) => (
                    <option key={st} value={st}>
                      {HANDBOOK_STAGE_LABELS[st]}
                    </option>
                  ))}
                </select>
              </label>
              <label className="rsi-pe-field">
                <span className="rsi-pe-label">标的范围（例外匹配）</span>
                <input
                  className="rsi-pe-input"
                  value={evalScope}
                  onChange={(e) => setEvalScope(e.target.value)}
                  placeholder="例如 600519.SH"
                />
              </label>
              <label className="rsi-pe-field rsi-pe-field-wide">
                <span className="rsi-pe-label">决策上下文 JSON</span>
                <textarea
                  className="rsi-pe-textarea"
                  value={evalContextText}
                  onChange={(e) => setEvalContextText(e.target.value)}
                />
              </label>
              <div className="rsi-pe-field-wide rsi-pe-form-foot">
                <span className="rsi-pe-block-meta">每次预检均自动写入使用审计日志</span>
                <Button type="submit" variant="primary" size="sm" pending={submitting}>
                  <ShellIcon name="shield" />
                  执行预检
                </Button>
              </div>
            </form>

            {evalResult && (
              <div className="rsi-pe-result-strip" aria-live="polite">
                <div className="rsi-pe-result-head">
                  <span className="rsi-pe-cell-title">
                    预检结论（匹配 {evalResult.matched_count} 条规则）
                  </span>
                  <Badge
                    tone={
                      evalResult.blocked
                        ? 'danger'
                        : evalResult.warnings.length > 0
                          ? 'warning'
                          : 'success'
                    }
                  >
                    {evalResult.blocked
                      ? '硬红线阻断'
                      : evalResult.warnings.length > 0
                        ? `存在 ${evalResult.warnings.length} 项告警`
                        : '全部通过'}
                  </Badge>
                </div>
                {evalResult.hard_blocks.length > 0 && (
                  <ul className="rsi-pe-list">
                    {evalResult.hard_blocks.map((b) => (
                      <li key={b.rule_id} className="rsi-pe-list-item">
                        <div className="rsi-pe-result-head">
                          <span className="rsi-pe-cell-title">{b.title}</span>
                          <Badge tone="danger">硬红线·不可豁免</Badge>
                        </div>
                        <span className="rsi-pe-cell-sub">{b.reason}</span>
                      </li>
                    ))}
                  </ul>
                )}
                {evalResult.warnings.length > 0 && (
                  <ul className="rsi-pe-list">
                    {evalResult.warnings.map((w) => (
                      <li key={w.rule_id} className="rsi-pe-list-item">
                        <div className="rsi-pe-result-head">
                          <span className="rsi-pe-cell-title">{w.title}</span>
                          <Badge tone="warning">告警</Badge>
                        </div>
                        <span className="rsi-pe-cell-sub">{w.reason}</span>
                      </li>
                    ))}
                  </ul>
                )}
                {evalResult.waived_rules.length > 0 && (
                  <ul className="rsi-pe-list">
                    {evalResult.waived_rules.map((w) => (
                      <li key={w.rule_id} className="rsi-pe-list-item">
                        <div className="rsi-pe-result-head">
                          <span className="rsi-pe-cell-title">{w.title}</span>
                          <Badge tone="info">限时例外生效</Badge>
                        </div>
                        <span className="rsi-pe-cell-sub">
                          例外 {w.exception_id} · 截止 {w.expires_at}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}
          </div>

          <div className="rsi-pe-block">
            <div className="rsi-pe-block-head">
              <h3 className="rsi-pe-block-title">新增分层规则</h3>
              <span className="rsi-pe-block-meta">硬红线 / 情景剧本 / 决策前检查 / 案例教训</span>
            </div>
            <form className="rsi-pe-form-grid" onSubmit={handleCreateRule}>
              <label className="rsi-pe-field">
                <span className="rsi-pe-label">规则层级</span>
                <select
                  className="rsi-pe-select"
                  value={ruleLayer}
                  onChange={(e) => setRuleLayer(e.target.value as HandbookLayer)}
                >
                  {(Object.keys(HANDBOOK_LAYER_LABELS) as HandbookLayer[]).map((layer) => (
                    <option key={layer} value={layer}>
                      {HANDBOOK_LAYER_LABELS[layer]}
                    </option>
                  ))}
                </select>
              </label>
              <label className="rsi-pe-field">
                <span className="rsi-pe-label">规则标题</span>
                <input
                  className="rsi-pe-input"
                  value={ruleTitle}
                  onChange={(e) => setRuleTitle(e.target.value)}
                  placeholder="例如：资产负债率超过 60% 严禁建仓"
                />
              </label>
              <label className="rsi-pe-field">
                <span className="rsi-pe-label">适用阶段</span>
                <select
                  className="rsi-pe-select"
                  value={ruleStage}
                  onChange={(e) => setRuleStage(e.target.value as HandbookStage)}
                >
                  {(Object.keys(HANDBOOK_STAGE_LABELS) as HandbookStage[]).map((st) => (
                    <option key={st} value={st}>
                      {HANDBOOK_STAGE_LABELS[st]}
                    </option>
                  ))}
                </select>
              </label>
              <label className="rsi-pe-field">
                <span className="rsi-pe-label">触发字段</span>
                <input
                  className="rsi-pe-input"
                  value={ruleCondField}
                  onChange={(e) => setRuleCondField(e.target.value)}
                />
              </label>
              <label className="rsi-pe-field">
                <span className="rsi-pe-label">运算符</span>
                <select
                  className="rsi-pe-select"
                  value={ruleCondOp}
                  onChange={(e) => setRuleCondOp(e.target.value)}
                >
                  <option value="gt">&gt;</option>
                  <option value="gte">&gt;=</option>
                  <option value="lt">&lt;</option>
                  <option value="lte">&lt;=</option>
                </select>
              </label>
              <label className="rsi-pe-field">
                <span className="rsi-pe-label">阈值</span>
                <input
                  className="rsi-pe-input"
                  value={ruleCondThreshold}
                  onChange={(e) => setRuleCondThreshold(e.target.value)}
                />
              </label>
              <label className="rsi-pe-field rsi-pe-field-wide">
                <span className="rsi-pe-label">执行指引</span>
                <input
                  className="rsi-pe-input"
                  value={ruleGuidance}
                  onChange={(e) => setRuleGuidance(e.target.value)}
                  placeholder="触发后的处理步骤"
                />
              </label>
              <div className="rsi-pe-field-wide rsi-pe-form-foot">
                <span className="rsi-pe-block-meta">新规则自动生成 v1 历史快照</span>
                <Button type="submit" variant="primary" size="sm" pending={submitting}>
                  <ShellIcon name="plus" />
                  添加规则
                </Button>
              </div>
            </form>
          </div>

          <div className="rsi-pe-block">
            <div className="rsi-pe-block-head">
              <h3 className="rsi-pe-block-title">现行规则清单</h3>
              <span className="rsi-pe-block-meta">共 {rules.length} 条</span>
            </div>
            {rules.length === 0 ? (
              <div className="rsi-pe-empty">暂未录入手册规则，请先添加硬红线或决策前检查项。</div>
            ) : (
              <div className="rsi-pe-table-wrap">
                <table className="rsi-pe-table">
                  <thead>
                    <tr>
                      <th>规则</th>
                      <th>层级</th>
                      <th>适用阶段</th>
                      <th>豁免权限</th>
                      <th className="rsi-pe-num">版本</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rules.map((r) => (
                      <tr key={r.rule_id}>
                        <td>
                          <div className="rsi-pe-cell-title">{r.title}</div>
                          {r.action_guidance && (
                            <div className="rsi-pe-cell-sub">{r.action_guidance}</div>
                          )}
                        </td>
                        <td>
                          <Badge tone={HANDBOOK_LAYER_TONES[r.layer]}>
                            {HANDBOOK_LAYER_LABELS[r.layer]}
                          </Badge>
                        </td>
                        <td>
                          <span className="rsi-pe-inline-tags">
                            {r.applicability_tags.map((s) => HANDBOOK_STAGE_LABELS[s]).join(' · ')}
                          </span>
                        </td>
                        <td>
                          <Badge tone={r.waivable ? 'neutral' : 'danger'}>
                            {r.waivable ? '可限时例外' : '不可豁免'}
                          </Badge>
                        </td>
                        <td className="rsi-pe-num">v{r.version}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* ── Tab 2: Independent AI Blind Exam Center ─────────────────────────── */}
      {activeTab === 'exams' && (
        <div className="rsi-pe-section" role="tabpanel" aria-label="AI 独立盲评考场">
          <div className="rsi-pe-block">
            <div className="rsi-pe-block-head">
              <h3 className="rsi-pe-block-title">盲评成对评测结果（A/B 匿名对照）</h3>
              <span className="rsi-pe-block-meta">
                同题集匿名对照 · 自动剔除已暴露考题 · 出现严重回退立即阻断晋级
              </span>
            </div>
            {blindRuns.length === 0 ? (
              <div className="rsi-pe-empty">尚无盲评记录，可在下方发起独立新题 A/B 成对评测。</div>
            ) : (
              <div className="rsi-pe-table-wrap">
                <table className="rsi-pe-table">
                  <thead>
                    <tr>
                      <th>基线 vs 候选</th>
                      <th>blind_slot_A 准确率</th>
                      <th>blind_slot_B 准确率</th>
                      <th className="rsi-pe-num">计分新题</th>
                      <th className="rsi-pe-num">已剔除暴露题</th>
                      <th className="rsi-pe-num">严重错误(基/候)</th>
                      <th className="rsi-pe-num">成本差</th>
                      <th>回退门禁</th>
                    </tr>
                  </thead>
                  <tbody>
                    {blindRuns.map((run) => {
                      const verdict = summarizeBlindRunVerdict(run);
                      return (
                        <tr key={run.run_id}>
                          <td>
                            <div className="rsi-pe-cell-title">
                              {run.baseline_version} → {run.candidate_version}
                            </div>
                            <div className="rsi-pe-cell-sub">
                              {EXAM_POOL_LABELS[run.pool]} · 簇数 {run.cluster_count}
                            </div>
                          </td>
                          <td className="rsi-pe-num">
                            {formatAccuracyPct(run.blind_slots?.blind_slot_A?.accuracy)}
                          </td>
                          <td className="rsi-pe-num">
                            {formatAccuracyPct(run.blind_slots?.blind_slot_B?.accuracy)}
                          </td>
                          <td className="rsi-pe-num">{formatCountMetric(run.included_count)}</td>
                          <td className="rsi-pe-num">
                            {formatCountMetric(run.excluded_exposed_count)}
                          </td>
                          <td className="rsi-pe-num">
                            {formatCountMetric(run.metrics?.baseline?.critical_error_count)} /{' '}
                            {formatCountMetric(run.metrics?.candidate?.critical_error_count)}
                          </td>
                          <td className="rsi-pe-num">
                            {formatUsdMetric(run.metrics?.cost_delta_usd)}
                          </td>
                          <td>
                            <Badge tone={verdict.tone}>{verdict.label}</Badge>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}

            <form className="rsi-pe-form-grid" onSubmit={handleRunBlindEval}>
              <label className="rsi-pe-field">
                <span className="rsi-pe-label">基线版本</span>
                <input
                  className="rsi-pe-input"
                  value={baselineVer}
                  onChange={(e) => setBaselineVer(e.target.value)}
                />
              </label>
              <label className="rsi-pe-field">
                <span className="rsi-pe-label">候选版本</span>
                <input
                  className="rsi-pe-input"
                  value={candidateVer}
                  onChange={(e) => setCandidateVer(e.target.value)}
                />
              </label>
              <label className="rsi-pe-field rsi-pe-field-wide">
                <span className="rsi-pe-label">成对答题 JSON（submissions）</span>
                <textarea
                  className="rsi-pe-textarea"
                  value={blindSubmissionsJson}
                  onChange={(e) => setBlindSubmissionsJson(e.target.value)}
                />
              </label>
              <div className="rsi-pe-field-wide rsi-pe-form-foot">
                <span className="rsi-pe-block-meta">仅未暴露的 independent_unseen 题目计入盲评得分</span>
                <Button type="submit" variant="primary" size="sm" pending={submitting}>
                  <ShellIcon name="flask" />
                  运行盲评
                </Button>
              </div>
            </form>
          </div>

          <div className="rsi-pe-block">
            <div className="rsi-pe-block-head">
              <h3 className="rsi-pe-block-title">三池题库与防泄露隔离</h3>
              <span className="rsi-pe-block-meta">
                固定回归 / 独立新题 / 未来预测 · 同源簇标记 · 一旦暴露给调优即退出独立计分
              </span>
            </div>

            <form className="rsi-pe-form-grid" onSubmit={handleCreateQuestion}>
              <label className="rsi-pe-field">
                <span className="rsi-pe-label">题库池</span>
                <select
                  className="rsi-pe-select"
                  value={qPool}
                  onChange={(e) => setQPool(e.target.value as ExamPool)}
                >
                  {(Object.keys(EXAM_POOL_LABELS) as ExamPool[]).map((pool) => (
                    <option key={pool} value={pool}>
                      {EXAM_POOL_LABELS[pool]}
                    </option>
                  ))}
                </select>
              </label>
              <label className="rsi-pe-field">
                <span className="rsi-pe-label">同源簇 ID（source_cluster_id）</span>
                <input
                  className="rsi-pe-input"
                  value={qCluster}
                  onChange={(e) => setQCluster(e.target.value)}
                />
              </label>
              <label className="rsi-pe-field">
                <span className="rsi-pe-label">题目标题</span>
                <input
                  className="rsi-pe-input"
                  value={qTitle}
                  onChange={(e) => setQTitle(e.target.value)}
                  placeholder="例如：Q4 营收与毛利率客观复算"
                />
              </label>
              <label className="rsi-pe-field">
                <span className="rsi-pe-label">是否关键题</span>
                <select
                  className="rsi-pe-select"
                  value={qCritical ? 'yes' : 'no'}
                  onChange={(e) => setQCritical(e.target.value === 'yes')}
                >
                  <option value="yes">关键题（回退即阻断）</option>
                  <option value="no">常规题</option>
                </select>
              </label>
              <label className="rsi-pe-field rsi-pe-field-wide">
                <span className="rsi-pe-label">题目描述</span>
                <input
                  className="rsi-pe-input"
                  value={qPrompt}
                  onChange={(e) => setQPrompt(e.target.value)}
                  placeholder="给出口径、时间范围与复算要求"
                />
              </label>
              <label className="rsi-pe-field rsi-pe-field-wide">
                <span className="rsi-pe-label">客观字段与容差 JSON（expected_fields）</span>
                <textarea
                  className="rsi-pe-textarea"
                  value={qExpectedJson}
                  onChange={(e) => setQExpectedJson(e.target.value)}
                />
              </label>
              <div className="rsi-pe-field-wide rsi-pe-form-foot">
                <span className="rsi-pe-block-meta">客观评分自动定位首个偏离字段 first_error_field</span>
                <Button type="submit" variant="primary" size="sm" pending={submitting}>
                  <ShellIcon name="plus" />
                  录入考题
                </Button>
              </div>
            </form>

            {questions.length === 0 ? (
              <div className="rsi-pe-empty">题库为空，请先录入独立新题或固定回归题。</div>
            ) : (
              <div className="rsi-pe-table-wrap">
                <table className="rsi-pe-table">
                  <thead>
                    <tr>
                      <th>考题</th>
                      <th>题库池</th>
                      <th>同源簇</th>
                      <th>泄露状态</th>
                      <th className="rsi-pe-num">操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {questions.map((q) => (
                      <tr key={q.question_id}>
                        <td>
                          <div className="rsi-pe-cell-title">{q.title}</div>
                          <div className="rsi-pe-cell-sub">
                            {q.question_id} · 字段数 {q.expected_fields.length}
                            {q.is_critical ? ' · 关键题' : ''}
                          </div>
                        </td>
                        <td>
                          <Badge tone="neutral">{EXAM_POOL_LABELS[q.pool]}</Badge>
                        </td>
                        <td>{q.source_cluster_id}</td>
                        <td>
                          <Badge tone={q.exposed_to_tuning ? 'warning' : 'success'}>
                            {q.exposed_to_tuning ? '已暴露·已剔除' : '未暴露·有效'}
                          </Badge>
                        </td>
                        <td className="rsi-pe-num">
                          <div className="rsi-pe-row-actions">
                            {!q.exposed_to_tuning && (
                              <Button
                                type="button"
                                variant="ghost"
                                size="sm"
                                pending={submitting}
                                onClick={() => void handleMarkExposed(q.question_id)}
                              >
                                标记已暴露
                              </Button>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* ── Tab 3: Confirmed & Revocable Memory Vault ───────────────────────── */}
      {activeTab === 'memory' && (
        <div className="rsi-pe-section" role="tabpanel" aria-label="可撤销长期记忆">
          <div className="rsi-pe-block">
            <div className="rsi-pe-block-head">
              <h3 className="rsi-pe-block-title">登记长期记忆</h3>
              <span className="rsi-pe-block-meta">
                未确认的 AI 推断绝不注入活跃偏好；撤销操作自动向下游衍生摘要传播且回滚不复活
              </span>
            </div>
            <form className="rsi-pe-form-grid" onSubmit={handleCreateMemory}>
              <label className="rsi-pe-field">
                <span className="rsi-pe-label">来源类型</span>
                <select
                  className="rsi-pe-select"
                  value={memOrigin}
                  onChange={(e) => setMemOrigin(e.target.value as MemoryOriginType)}
                >
                  {(Object.keys(MEMORY_ORIGIN_LABELS) as MemoryOriginType[]).map((origin) => (
                    <option key={origin} value={origin}>
                      {MEMORY_ORIGIN_LABELS[origin]}
                    </option>
                  ))}
                </select>
              </label>
              <label className="rsi-pe-field">
                <span className="rsi-pe-label">标题</span>
                <input
                  className="rsi-pe-input"
                  value={memTitle}
                  onChange={(e) => setMemTitle(e.target.value)}
                  placeholder="例如：偏好自由现金流覆盖分红的标的"
                />
              </label>
              <label className="rsi-pe-field rsi-pe-field-wide">
                <span className="rsi-pe-label">记忆内容</span>
                <textarea
                  className="rsi-pe-textarea"
                  value={memContent}
                  onChange={(e) => setMemContent(e.target.value)}
                  placeholder="记录原文、方法、实验结论或失败教训"
                />
              </label>
              <div className="rsi-pe-field-wide rsi-pe-form-foot">
                <span className="rsi-pe-block-meta">AI 推断强制落入待确认队列</span>
                <Button type="submit" variant="primary" size="sm" pending={submitting}>
                  <ShellIcon name="plus" />
                  登记记忆
                </Button>
              </div>
            </form>
          </div>

          <div className="rsi-pe-block">
            <div className="rsi-pe-block-head">
              <h3 className="rsi-pe-block-title">记忆库与下游衍生撤销追踪</h3>
              <span className="rsi-pe-block-meta">共 {memories.length} 条</span>
            </div>
            {memories.length === 0 ? (
              <div className="rsi-pe-empty">记忆库为空，新增条目需经确认后方能进入活跃上下文。</div>
            ) : (
              <div className="rsi-pe-table-wrap">
                <table className="rsi-pe-table">
                  <thead>
                    <tr>
                      <th>记忆条目</th>
                      <th>来源</th>
                      <th>确认状态</th>
                      <th className="rsi-pe-num">衍生摘要</th>
                      <th className="rsi-pe-num">已传播撤销</th>
                      <th className="rsi-pe-num">操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {memories.map((m) => (
                      <tr key={m.memory_id}>
                        <td>
                          <div className="rsi-pe-cell-title">{m.title}</div>
                          <div className="rsi-pe-cell-sub">{m.content}</div>
                        </td>
                        <td>
                          <Badge tone="neutral">{MEMORY_ORIGIN_LABELS[m.origin_type]}</Badge>
                        </td>
                        <td>
                          <Badge tone={MEMORY_STATUS_TONES[m.confirmation_status]}>
                            {MEMORY_STATUS_LABELS[m.confirmation_status]}
                          </Badge>
                        </td>
                        <td className="rsi-pe-num">{formatCountMetric(m.derivation_count)}</td>
                        <td className="rsi-pe-num">
                          {formatCountMetric(m.revocation_required_count)}
                        </td>
                        <td className="rsi-pe-num">
                          <div className="rsi-pe-row-actions">
                            {m.confirmation_status === 'pending_user_confirm' && (
                              <Button
                                type="button"
                                variant="primary"
                                size="sm"
                                pending={submitting}
                                onClick={() => void handleConfirmMemory(m.memory_id)}
                              >
                                确认
                              </Button>
                            )}
                            {m.confirmation_status !== 'revoked' && (
                              <Button
                                type="button"
                                variant="danger"
                                size="sm"
                                pending={submitting}
                                onClick={() => void handleRevokeMemory(m.memory_id)}
                              >
                                撤销
                              </Button>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* ── Tab 4: Personal Research Workflow Templates ─────────────────────── */}
      {activeTab === 'templates' && (
        <div className="rsi-pe-section" role="tabpanel" aria-label="个人流程模板">
          <div className="rsi-pe-block">
            <div className="rsi-pe-block-head">
              <h3 className="rsi-pe-block-title">自然语言生成个人投研流程模板</h3>
              <span className="rsi-pe-block-meta">
                自动拆离「固定规则」「每次输入」「待澄清歧义」，支持分支与选择性对比
              </span>
            </div>
            <form className="rsi-pe-form-grid" onSubmit={handleCreateTemplate}>
              <label className="rsi-pe-field">
                <span className="rsi-pe-label">模板名称</span>
                <input
                  className="rsi-pe-input"
                  value={tplName}
                  onChange={(e) => setTplName(e.target.value)}
                  placeholder="例如：季报深度复盘流程"
                />
              </label>
              <label className="rsi-pe-field">
                <span className="rsi-pe-label">Dry-Run 样例输入 JSON</span>
                <input
                  className="rsi-pe-input"
                  value={dryRunInputsJson}
                  onChange={(e) => setDryRunInputsJson(e.target.value)}
                />
              </label>
              <label className="rsi-pe-field rsi-pe-field-wide">
                <span className="rsi-pe-label">自然语言流程说明</span>
                <textarea
                  className="rsi-pe-textarea"
                  value={tplNlSpec}
                  onChange={(e) => setTplNlSpec(e.target.value)}
                />
              </label>
              <div className="rsi-pe-field-wide rsi-pe-form-foot">
                <span className="rsi-pe-block-meta">使用 {'{input_name}'} 声明每次运行参数</span>
                <Button type="submit" variant="primary" size="sm" pending={submitting}>
                  <ShellIcon name="plus" />
                  创建模板
                </Button>
              </div>
            </form>
          </div>

          <div className="rsi-pe-block">
            <div className="rsi-pe-block-head">
              <h3 className="rsi-pe-block-title">个人流程模板库</h3>
              <span className="rsi-pe-block-meta">共 {templates.length} 套模板</span>
            </div>
            {templates.length === 0 ? (
              <div className="rsi-pe-empty">暂无流程模板，请先用自然语言或结构化步骤创建。</div>
            ) : (
              <div className="rsi-pe-table-wrap">
                <table className="rsi-pe-table">
                  <thead>
                    <tr>
                      <th>模板</th>
                      <th>分支 / 版本</th>
                      <th className="rsi-pe-num">固定规则</th>
                      <th className="rsi-pe-num">每次输入</th>
                      <th className="rsi-pe-num">待澄清歧义</th>
                      <th className="rsi-pe-num">步骤</th>
                      <th className="rsi-pe-num">操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {templates.map((tpl) => (
                      <tr key={tpl.template_id}>
                        <td>
                          <div className="rsi-pe-cell-title">{tpl.name}</div>
                          {tpl.open_ambiguities.length > 0 && (
                            <div className="rsi-pe-cell-sub">
                              待澄清：{tpl.open_ambiguities[0]}
                            </div>
                          )}
                        </td>
                        <td>
                          {tpl.branch_name} · v{tpl.version}
                        </td>
                        <td className="rsi-pe-num">{formatCountMetric(tpl.fixed_rules.length)}</td>
                        <td className="rsi-pe-num">
                          {formatCountMetric(tpl.per_run_inputs.length)}
                        </td>
                        <td className="rsi-pe-num">
                          {formatCountMetric(tpl.open_ambiguities.length)}
                        </td>
                        <td className="rsi-pe-num">{formatCountMetric(tpl.step_count)}</td>
                        <td className="rsi-pe-num">
                          <div className="rsi-pe-row-actions">
                            <Button
                              type="button"
                              variant="primary"
                              size="sm"
                              pending={submitting}
                              onClick={() => void handleDryRun(tpl.template_id)}
                            >
                              3 阶段试跑
                            </Button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {latestDryRun && (
            <div className="rsi-pe-block">
              <div className="rsi-pe-block-head">
                <h3 className="rsi-pe-block-title">3 阶段 Dry-Run 诊断视图</h3>
                <span className="rsi-pe-block-meta">
                  预估成本 {formatUsdMetric(latestDryRun.estimated_total_cost_usd)} · 零实时副作用
                </span>
              </div>
              <div className="rsi-pe-stage-grid">
                {latestDryRun.stages.map((st) => (
                  <div key={st.stage} className="rsi-pe-stage-col">
                    <div className="rsi-pe-stage-head">
                      <span className="rsi-pe-stage-name">{DRY_RUN_STAGE_LABELS[st.stage]}</span>
                      <Badge tone={st.passed ? 'success' : 'danger'}>
                        {st.passed ? '通过' : '阻断'}
                      </Badge>
                    </div>
                    {st.stage === 'schema_dependency_check' && (
                      <div className="rsi-pe-cell-sub">
                        缺失输入 {(st.missing_inputs ?? []).length} · 依赖错误{' '}
                        {(st.dependency_errors ?? []).length} · 歧义{' '}
                        {(st.unresolved_ambiguities ?? []).length}
                      </div>
                    )}
                    {st.stage === 'boundary_simulation' && (
                      <div className="rsi-pe-cell-sub">
                        边界异常 {(st.boundary_errors ?? []).length} · 隔离副作用{' '}
                        {(st.suppressed_side_effects ?? []).length} · 预估{' '}
                        {formatUsdMetric(st.estimated_total_cost_usd)}
                      </div>
                    )}
                    {st.stage === 'snapshot_replay' && (
                      <div className="rsi-pe-cell-sub">
                        已回放步骤 {formatCountMetric(st.replayed_steps)} · 实时副作用{' '}
                        {st.live_side_effects_executed ? '已触发' : '已严格拦截'}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {dryRuns.length > 0 && (
            <div className="rsi-pe-block">
              <div className="rsi-pe-block-head">
                <h3 className="rsi-pe-block-title">最近试跑记录</h3>
                <span className="rsi-pe-block-meta">共 {dryRuns.length} 次</span>
              </div>
              <div className="rsi-pe-table-wrap">
                <table className="rsi-pe-table">
                  <thead>
                    <tr>
                      <th>试跑 ID</th>
                      <th>模板版本</th>
                      <th>结果</th>
                      <th className="rsi-pe-num">预估成本</th>
                    </tr>
                  </thead>
                  <tbody>
                    {dryRuns.map((dr) => (
                      <tr key={dr.dry_run_id}>
                        <td>{dr.dry_run_id}</td>
                        <td>
                          {dr.template_id} · v{dr.template_version}
                        </td>
                        <td>
                          <Badge tone={dr.passed ? 'success' : 'warning'}>
                            {dr.passed ? '通过' : '存在缺陷'}
                          </Badge>
                        </td>
                        <td className="rsi-pe-num">
                          {formatUsdMetric(dr.estimated_total_cost_usd)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  );
}

export default PersonalExamHub;
