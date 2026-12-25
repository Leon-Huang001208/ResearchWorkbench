import { useCallback, useEffect, useMemo, useState } from 'react';
import { Badge, Button, RefreshButton, StateView, StatusBanner } from '../components';
import { withBase } from '../AccountHistoryWorkspace';

export type OnboardingState =
  | 'discovered'
  | 'triaged'
  | 'paused_for_decision'
  | 'mapped'
  | 'verified_l4'
  | 'awaiting_default_approval'
  | 'promoted'
  | 'rejected';

export interface OnboardingDecisionItem {
  decision_id: string;
  category: string;
  title: string;
  reason: string;
  affected_capabilities: string[];
  blocking: boolean;
  status: 'pending' | 'approved' | 'rejected' | 'deferred' | string;
  resolved_by?: string | null;
  resolved_at?: string | null;
  resolution_note?: string | null;
}

export interface OnboardingDocProvenance {
  doc_url: string;
  section: string;
  extracted_at: string;
  excerpt_hash: string;
  doc_version?: string;
  raw_excerpt?: string;
}

export interface OnboardingMappingItem {
  source_field: string;
  canonical_field: string | null;
  status: string;
  source_unit: string;
  target_unit: string;
  scale_factor: number;
  retain_raw_value: boolean;
  confidence: number;
  rationale: string;
  candidate_alternatives?: string[];
  provenance: OnboardingDocProvenance;
}

export interface OnboardingEquivalenceData {
  capability_id: string;
  sample_count: number;
  field_match_rate: number;
  numeric_match_rate: number;
  passed: boolean;
  matched_fields: string[];
  missing_fields: string[];
  unit_scale_mismatches: Array<{
    canonical_field: string;
    source_field: string;
    observed_value: number;
    golden_value: number;
    suspected_scale_ratio?: number;
  }>;
  pit_gaps: string[];
  summary: string;
}

export interface OnboardingLayerGate {
  layer: 'L1' | 'L2' | 'L3' | 'L4' | string;
  name: string;
  passed: boolean;
  checks_passed: string[];
  checks_failed: string[];
  detail: string;
}

export interface OnboardingVerificationData {
  source_id: string;
  capability_id: string;
  gates: OnboardingLayerGate[];
  highest_passed_layer: string;
  admitted_l4: boolean;
  auto_select_eligible: boolean;
  observation_period_required: boolean;
  long_term_default_changed: boolean;
  verdict: string;
  summary: string;
}

export interface OnboardingDriftAlertItem {
  alert_id: string;
  task_id: string;
  source_id: string;
  capability_id: string;
  drift_type: string;
  severity: 'critical' | 'warning' | 'info' | string;
  detected_at: string;
  summary: string;
  evidence: Record<string, unknown>;
  recommended_action: string;
  auto_repair_eligible: boolean;
  status: string;
}

export interface OnboardingDefaultApproval {
  approval_id: string;
  task_id: string;
  source_id: string;
  capability_ids: string[];
  approved_by: string;
  approved_at: string;
  rationale: string;
}

export interface OnboardingTaskItem {
  task_id: string;
  source_id: string;
  display_name: string;
  state: OnboardingState | string;
  created_at: string;
  updated_at: string;
  candidate?: {
    doc_url?: string;
    license_type?: string;
    cost_tier?: string;
    storage_rights?: string;
    redistribution_rights?: string;
    research_question?: string;
  };
  triage?: {
    verdict: string;
    auto_proceed_allowed: boolean;
    summary: string;
    proceedable_capabilities: string[];
    paused_capabilities: string[];
    blocked_capabilities: string[];
  } | null;
  doc_spec?: {
    doc_url: string;
    doc_version: string;
    endpoint: string;
    method: string;
    pagination: string;
    security_flags?: string[];
    unknown_attributes?: string[];
    provenance_records?: OnboardingDocProvenance[];
  } | null;
  mappings: OnboardingMappingItem[];
  equivalence?: OnboardingEquivalenceData | null;
  implementation_plan?: {
    tier: string;
    rationale: string;
    rejected_lower_tiers?: Array<{ tier: string; reason: string }>;
  } | null;
  verification?: OnboardingVerificationData | null;
  decisions: OnboardingDecisionItem[];
  pending_decisions_count: number;
  drift_alerts: OnboardingDriftAlertItem[];
  open_drift_alerts_count: number;
  default_source_approval?: OnboardingDefaultApproval | null;
  completed_steps: Array<{
    step_name: string;
    completed_at: string;
    summary: string;
  }>;
  last_resume?: {
    resumed_at: string;
    skipped_completed_steps: string[];
    next_recommended_step: string;
  } | null;
}

export interface OnboardingWorkspacePanelProps {
  /** Pre-seeded tasks for deterministic hydration or tests. */
  initialTasks?: OnboardingTaskItem[];
  /** Current actor identity for explicit decision & default-source approvals. */
  actor?: string;
  /** Disable automatic fetch on mount (for pre-seeded unit tests). */
  disableAutoFetch?: boolean;
  /** Optional custom fetch implementation. */
  fetcher?: typeof fetch;
  /** Optional close callback when displayed inside DataHubCenterWorkspace. */
  onClose?: () => void;
}

const STATE_META: Record<
  string,
  { label: string; tone: 'neutral' | 'info' | 'success' | 'warning' | 'danger' }
> = {
  discovered: { label: '已发现', tone: 'neutral' },
  triaged: { label: '已分诊可推进', tone: 'info' },
  paused_for_decision: { label: '局部等待决策', tone: 'warning' },
  mapped: { label: '已完成映射', tone: 'info' },
  verified_l4: { label: 'L4 已准入', tone: 'success' },
  awaiting_default_approval: { label: '待默认源审批', tone: 'warning' },
  promoted: { label: '已晋升默认源', tone: 'success' },
  rejected: { label: '已拦截/拒绝', tone: 'danger' },
};

const TIER_LABELS: Record<string, string> = {
  reuse: '第 1 层 · 复用现有能力',
  declarative_config: '第 2 层 · 声明式配置',
  adapter: '第 3 层 · 专业协议适配器',
  hot_pluggable_plugin: '第 4 层 · 独立可插拔插件',
};

function decisionTone(status: string): 'warning' | 'success' | 'danger' | 'neutral' {
  if (status === 'approved') return 'success';
  if (status === 'rejected') return 'danger';
  if (status === 'pending') return 'warning';
  return 'neutral';
}

function severityTone(severity: string): 'danger' | 'warning' | 'info' {
  if (severity === 'critical') return 'danger';
  if (severity === 'warning') return 'warning';
  return 'info';
}

function mappingTone(status: string): 'success' | 'warning' | 'danger' | 'info' {
  if (status === 'auto_confirmed') return 'success';
  if (status === 'conversion_required') return 'info';
  if (status === 'ambiguous' || status === 'conflict') return 'danger';
  return 'warning';
}

export function OnboardingWorkspacePanel({
  initialTasks,
  actor = 'analyst',
  disableAutoFetch = false,
  fetcher,
  onClose,
}: OnboardingWorkspacePanelProps) {
  const [tasks, setTasks] = useState<OnboardingTaskItem[]>(() => initialTasks ?? []);
  const [selectedTaskId, setSelectedTaskId] = useState<string>(
    () => initialTasks?.[0]?.task_id ?? '',
  );
  const [loading, setLoading] = useState(false);
  const [busyAction, setBusyAction] = useState('');
  const [errorMsg, setErrorMsg] = useState('');
  const [noticeMsg, setNoticeMsg] = useState('');
  const [approvalRationale, setApprovalRationale] = useState('');
  const [explicitChecked, setExplicitChecked] = useState(false);

  const getFetch = useCallback(() => {
    return fetcher || (typeof globalThis.fetch === 'function' ? globalThis.fetch.bind(globalThis) : null);
  }, [fetcher]);

  const loadTasks = useCallback(async () => {
    const fetchFn = getFetch();
    if (!fetchFn) return;
    setLoading(true);
    setErrorMsg('');
    try {
      const res = await fetchFn(withBase('/api/research/datahub/onboarding/tasks?limit=50'), {
        credentials: 'same-origin',
        cache: 'no-store',
        headers: { Accept: 'application/json' },
      });
      if (!res.ok) {
        setErrorMsg(`加载 AI 接入工作区失败（HTTP ${res.status}）`);
        return;
      }
      const data = (await res.json()) as { items?: OnboardingTaskItem[] };
      const items = Array.isArray(data.items) ? data.items : [];
      setTasks(items);
      if (items.length > 0 && !items.some((t) => t.task_id === selectedTaskId)) {
        setSelectedTaskId(items[0].task_id);
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : '加载接入任务列表失败');
    } finally {
      setLoading(false);
    }
  }, [getFetch, selectedTaskId]);

  useEffect(() => {
    if (disableAutoFetch) return;
    void loadTasks();
  }, [disableAutoFetch, loadTasks]);

  const activeTask = useMemo(
    () => tasks.find((t) => t.task_id === selectedTaskId) ?? tasks[0] ?? null,
    [tasks, selectedTaskId],
  );

  const replaceTask = useCallback((updated: OnboardingTaskItem) => {
    setTasks((prev) => {
      const exists = prev.some((t) => t.task_id === updated.task_id);
      return exists ? prev.map((t) => (t.task_id === updated.task_id ? updated : t)) : [updated, ...prev];
    });
    setSelectedTaskId(updated.task_id);
  }, []);

  const postWrite = useCallback(
    async (path: string, bodyObj?: Record<string, unknown>): Promise<OnboardingTaskItem | null> => {
      const fetchFn = getFetch();
      if (!fetchFn) {
        setErrorMsg('当前环境不支持网络请求');
        return null;
      }
      const serialized = JSON.stringify(bodyObj ?? {});
      const res = await fetchFn(withBase(path), {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'application/json',
          'X-Research-User-Action': '?1',
        },
        body: serialized,
      });
      const payload = (await res.json().catch(() => ({}))) as {
        task_id?: string;
        task?: OnboardingTaskItem;
        error?: { code?: string; message?: string };
      };
      if (!res.ok) {
        setErrorMsg(payload.error?.message || `操作未通过（HTTP ${res.status}）`);
        return null;
      }
      const updated = (payload.task ?? (payload.task_id ? payload : null)) as OnboardingTaskItem | null;
      if (updated) {
        replaceTask(updated);
      }
      return updated;
    },
    [getFetch, replaceTask],
  );

  const handleDecision = useCallback(
    async (taskId: string, decisionId: string, action: 'approve' | 'reject' | 'defer') => {
      setBusyAction(`decision:${decisionId}`);
      setErrorMsg('');
      setNoticeMsg('');
      try {
        const updated = await postWrite(
          `/api/research/datahub/onboarding/tasks/${encodeURIComponent(taskId)}/decisions/${encodeURIComponent(decisionId)}`,
          {
            action,
            actor,
            rationale: `用户在接入工作区执行 ${action}`,
          },
        );
        if (updated) {
          setNoticeMsg(`待决事项 ${decisionId} 已更新为 ${action}，当前状态：${updated.state}`);
        }
      } finally {
        setBusyAction('');
      }
    },
    [actor, postWrite],
  );

  const handleResume = useCallback(
    async (taskId: string) => {
      setBusyAction(`resume:${taskId}`);
      setErrorMsg('');
      setNoticeMsg('');
      try {
        const updated = await postWrite(
          `/api/research/datahub/onboarding/tasks/${encodeURIComponent(taskId)}/resume`,
          {},
        );
        if (updated) {
          const skipped = updated.last_resume?.skipped_completed_steps?.length ?? 0;
          setNoticeMsg(`已从断点恢复任务 ${taskId}（跳过 ${skipped} 项已完成步骤，不重复执行）。`);
        }
      } finally {
        setBusyAction('');
      }
    },
    [postWrite],
  );

  const handleApproveDefault = useCallback(
    async (taskId: string) => {
      setErrorMsg('');
      setNoticeMsg('');
      if (!explicitChecked || !approvalRationale.trim()) {
        setErrorMsg('晋升长期默认数据源必须勾选显式确认并填写审批理由。');
        return;
      }
      setBusyAction(`promote:${taskId}`);
      try {
        const updated = await postWrite(
          `/api/research/datahub/onboarding/tasks/${encodeURIComponent(taskId)}/promote-default`,
          {
            mode: 'approve',
            explicit_user_approval: true,
            auto_promote: false,
            actor,
            rationale: approvalRationale.trim(),
          },
        );
        if (updated) {
          setApprovalRationale('');
          setExplicitChecked(false);
          setNoticeMsg(
            `已显式批准将 ${updated.source_id} 晋升为长期默认数据源（审批单：${updated.default_source_approval?.approval_id || '--'}）。`,
          );
        }
      } finally {
        setBusyAction('');
      }
    },
    [actor, approvalRationale, explicitChecked, postWrite],
  );

  const totalPendingDecisions = useMemo(
    () => tasks.reduce((sum, t) => sum + (t.pending_decisions_count || 0), 0),
    [tasks],
  );
  const totalOpenDrifts = useMemo(
    () => tasks.reduce((sum, t) => sum + (t.open_drift_alerts_count || 0), 0),
    [tasks],
  );
  const totalL4Ready = useMemo(
    () => tasks.filter((t) => Boolean(t.verification?.admitted_l4)).length,
    [tasks],
  );

  return (
    <section
      className="rwb-dhc-section rwb-onb-root"
      data-onboarding-workspace=""
      aria-label="AI 自主数据源接入工作区"
    >
      <div className="rwb-dhc-section-head">
        <div className="rwb-dhc-head-copy">
          <p className="rwb-dhc-eyebrow">AI AUTONOMOUS ONBOARDING WORKSPACE · R1 / R2 / R19</p>
          <h3 className="rwb-dhc-title">AI 自主数据源接入与维护工作区</h3>
          <p className="rwb-dhc-subtitle">
            支持许可/费用自动分诊、局部待决队列、文档出处与金标等价比对、L1–L4 分层准入、漂移告警与长期默认源显式审批。
          </p>
        </div>
        <div className="rwb-dhc-head-actions">
          <RefreshButton
            size="sm"
            label="刷新任务"
            loadingLabel="刷新中…"
            loading={loading}
            onClick={() => void loadTasks()}
            data-onboarding-refresh=""
          />
          {onClose ? (
            <Button variant="ghost" size="sm" onClick={onClose} data-onboarding-close="">
              收起
            </Button>
          ) : null}
        </div>
      </div>

      {errorMsg ? (
        <StatusBanner tone="danger" onDismiss={() => setErrorMsg('')} data-onboarding-error="">
          {errorMsg}
        </StatusBanner>
      ) : null}

      {noticeMsg ? (
        <StatusBanner tone="success" onDismiss={() => setNoticeMsg('')} data-onboarding-notice="">
          {noticeMsg}
        </StatusBanner>
      ) : null}

      {/* Flat KPI band (zero vertical dividers per UI_STANDARDS) */}
      <div className="rwb-dhc-kpi-band" data-onboarding-kpis="">
        <div className="rwb-dhc-kpi">
          <span className="rwb-dhc-kpi-label">接入任务总数</span>
          <span className="rwb-dhc-kpi-val rwb-dhc-num">{tasks.length}</span>
        </div>
        <div className="rwb-dhc-kpi">
          <span className="rwb-dhc-kpi-label">待决事项（许可/费用/授权）</span>
          <span className={`rwb-dhc-kpi-val rwb-dhc-num${totalPendingDecisions > 0 ? ' is-warning' : ''}`}>
            {totalPendingDecisions}
          </span>
        </div>
        <div className="rwb-dhc-kpi">
          <span className="rwb-dhc-kpi-label">已通过 L4 准入</span>
          <span className="rwb-dhc-kpi-val rwb-dhc-num is-success">{totalL4Ready}</span>
        </div>
        <div className="rwb-dhc-kpi">
          <span className="rwb-dhc-kpi-label">未解决漂移告警</span>
          <span className={`rwb-dhc-kpi-val rwb-dhc-num${totalOpenDrifts > 0 ? ' is-danger' : ''}`}>
            {totalOpenDrifts}
          </span>
        </div>
      </div>

      {loading && tasks.length === 0 ? (
        <StateView variant="loading" layout="table" title="正在加载 AI 自主接入任务…" />
      ) : tasks.length === 0 ? (
        <StateView variant="empty" title="暂无进行中的数据源接入任务">
          提交候选数据源或研究缺口后，工作区将自动完成许可分诊、文档出处解析、语义映射与 L1–L4 准入验证。
        </StateView>
      ) : (
        <div className="rwb-onb-layout">
          {/* Task Selector Strip */}
          <div className="rwb-onb-task-list" role="list" aria-label="接入任务列表" data-onboarding-task-list="">
            {tasks.map((task) => {
              const meta = STATE_META[task.state] || { label: task.state, tone: 'neutral' as const };
              const isSelected = activeTask?.task_id === task.task_id;
              return (
                <button
                  key={task.task_id}
                  type="button"
                  className={`rwb-dhc-source-toggle${isSelected ? ' is-selected' : ''}`}
                  onClick={() => setSelectedTaskId(task.task_id)}
                  data-onboarding-task-select={task.task_id}
                  aria-pressed={isSelected}
                >
                  <span>{task.display_name}</span>
                  <Badge tone={meta.tone} size="sm">
                    {meta.label}
                  </Badge>
                </button>
              );
            })}
          </div>

          {activeTask ? (
            <div className="rwb-dhc-section" data-onboarding-active-task={activeTask.task_id}>
              {/* Active task summary & Resumable state header */}
              <div className="rwb-dhc-triage-row" data-onboarding-state-bar="">
                <div className="rwb-dhc-triage-row-copy">
                  <div className="rwb-dhc-triage-row-head">
                    <span className="rwb-dhc-triage-row-title">
                      {activeTask.display_name}（<span className="rwb-dhc-mono">{activeTask.source_id}</span>）
                    </span>
                    <Badge tone={(STATE_META[activeTask.state] || { tone: 'neutral' }).tone} size="sm">
                      {(STATE_META[activeTask.state] || { label: activeTask.state }).label}
                    </Badge>
                    {activeTask.triage ? (
                      <Badge
                        tone={
                          activeTask.triage.verdict === 'auto_proceed'
                            ? 'success'
                            : activeTask.triage.verdict === 'blocked'
                              ? 'danger'
                              : 'warning'
                        }
                        size="sm"
                      >
                        分诊：{activeTask.triage.verdict}
                      </Badge>
                    ) : null}
                  </div>
                  <p className="rwb-dhc-triage-row-detail">
                    {activeTask.triage?.summary || '等待分诊与验证。'}
                    {' · '}已完成检查点 <span className="rwb-dhc-num">{activeTask.completed_steps.length}</span> 步
                    {activeTask.last_resume
                      ? ` · 上次断点恢复跳过 ${activeTask.last_resume.skipped_completed_steps.length} 步`
                      : ''}
                  </p>
                </div>
                <div className="rwb-dhc-head-actions">
                  {activeTask.state !== 'rejected' && activeTask.state !== 'promoted' ? (
                    <Button
                      variant="secondary"
                      size="sm"
                      pending={busyAction === `resume:${activeTask.task_id}`}
                      onClick={() => void handleResume(activeTask.task_id)}
                      data-onboarding-resume-btn={activeTask.task_id}
                    >
                      断点恢复
                    </Button>
                  ) : null}
                </div>
              </div>

              {/* 1. Decision Queue Cards */}
              <section className="rwb-dhc-section" data-onboarding-decision-queue="" aria-label="用户待决队列">
                <div className="rwb-dhc-section-head">
                  <h4 className="rwb-dhc-section-title">
                    <span>待决队列（许可 / 费用 / 授权 / 存储权利）</span>
                    <span className="rwb-dhc-section-meta rwb-dhc-num">
                      {activeTask.pending_decisions_count} 项待处理
                    </span>
                  </h4>
                </div>
                {activeTask.decisions.length === 0 ? (
                  <p className="rwb-dhc-subtitle">无阻塞性待决事项，符合条件的能力可自动推进至 L4 准入验证。</p>
                ) : (
                  <div className="rwb-dhc-triage-list">
                    {activeTask.decisions.map((dec) => (
                      <div
                        key={dec.decision_id}
                        className="rwb-dhc-triage-row"
                        data-onboarding-decision-card={dec.decision_id}
                        data-decision-status={dec.status}
                      >
                        <div className="rwb-dhc-triage-row-copy">
                          <div className="rwb-dhc-triage-row-head">
                            <span className="rwb-dhc-triage-row-title">{dec.title}</span>
                            <Badge tone={decisionTone(dec.status)} size="sm">
                              {dec.status}
                            </Badge>
                            <Badge tone="neutral" size="sm">
                              {dec.category}
                            </Badge>
                          </div>
                          <p className="rwb-dhc-triage-row-detail">
                            {dec.reason}
                            {dec.affected_capabilities.length > 0
                              ? ` · 影响能力：${dec.affected_capabilities.join(', ')}`
                              : ''}
                          </p>
                        </div>
                        {dec.status === 'pending' ? (
                          <div className="rwb-dhc-head-actions">
                            <Button
                              variant="primary"
                              size="sm"
                              pending={busyAction === `decision:${dec.decision_id}`}
                              onClick={() => void handleDecision(activeTask.task_id, dec.decision_id, 'approve')}
                              data-decision-approve={dec.decision_id}
                            >
                              批准
                            </Button>
                            <Button
                              variant="secondary"
                              size="sm"
                              pending={busyAction === `decision:${dec.decision_id}`}
                              onClick={() => void handleDecision(activeTask.task_id, dec.decision_id, 'defer')}
                              data-decision-defer={dec.decision_id}
                            >
                              暂缓
                            </Button>
                            <Button
                              variant="danger"
                              size="sm"
                              pending={busyAction === `decision:${dec.decision_id}`}
                              onClick={() => void handleDecision(activeTask.task_id, dec.decision_id, 'reject')}
                              data-decision-reject={dec.decision_id}
                            >
                              拒绝
                            </Button>
                          </div>
                        ) : (
                          <span className="rwb-dhc-subtitle">
                            {dec.resolved_by ? `已由 ${dec.resolved_by} 处理` : '已处理'}
                          </span>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </section>

              {/* 2. Provenance & Equivalence Diff */}
              <section
                className="rwb-dhc-section"
                data-onboarding-provenance-diff=""
                aria-label="文档出处与语义等价比对"
              >
                <div className="rwb-dhc-section-head">
                  <h4 className="rwb-dhc-section-title">
                    <span>文档出处、语义映射与金标等价比对</span>
                    {activeTask.equivalence ? (
                      <span className="rwb-dhc-section-meta rwb-dhc-num">
                        匹配率 {(activeTask.equivalence.field_match_rate * 100).toFixed(1)}%
                      </span>
                    ) : null}
                  </h4>
                </div>

                {activeTask.doc_spec ? (
                  <div className="rwb-dhc-diff-box" data-onboarding-doc-provenance="">
                    <div className="rwb-dhc-triage-row-head">
                      <span className="rwb-dhc-triage-row-title">
                        端点 <span className="rwb-dhc-mono">{activeTask.doc_spec.method} {activeTask.doc_spec.endpoint}</span>
                      </span>
                      <Badge tone="neutral" size="sm">
                        版本 {activeTask.doc_spec.doc_version}
                      </Badge>
                      <Badge tone="neutral" size="sm">
                        分页 {activeTask.doc_spec.pagination}
                      </Badge>
                    </div>
                    <p className="rwb-dhc-subtitle rwb-dhc-mono" data-tooltip={activeTask.doc_spec.doc_url}>
                      出处文档：{activeTask.doc_spec.doc_url}
                    </p>
                    {activeTask.doc_spec.security_flags && activeTask.doc_spec.security_flags.length > 0 ? (
                      <StatusBanner tone="warning">
                        安全隔离：已拦截外部文档中 {activeTask.doc_spec.security_flags.length} 条非授权指令声明（外部文档永不提升接入权限）。
                      </StatusBanner>
                    ) : null}
                  </div>
                ) : null}

                {activeTask.mappings.length > 0 ? (
                  <div className="rwb-dhc-table-scroll">
                    <table className="rwb-dhc-table" data-onboarding-mappings-table="">
                      <thead>
                        <tr>
                          <th>源字段</th>
                          <th>标准字段</th>
                          <th>单位 / 换算</th>
                          <th>状态</th>
                          <th>出处章节与摘要 Hash</th>
                        </tr>
                      </thead>
                      <tbody>
                        {activeTask.mappings.map((m) => (
                          <tr key={m.source_field} data-mapping-field={m.source_field}>
                            <td className="rwb-dhc-mono">{m.source_field}</td>
                            <td className="rwb-dhc-mono">{m.canonical_field || '--'}</td>
                            <td className="rwb-dhc-num">
                              {m.source_unit} → {m.target_unit}
                              {m.scale_factor !== 1 ? ` (×${m.scale_factor})` : ''}
                            </td>
                            <td>
                              <Badge tone={mappingTone(m.status)} size="sm">
                                {m.status}
                              </Badge>
                            </td>
                            <td className="rwb-dhc-mono" data-tooltip={m.provenance.excerpt_hash}>
                              {m.provenance.section} · {m.provenance.excerpt_hash.slice(0, 12)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <p className="rwb-dhc-subtitle">尚未执行文档解析与候选语义映射。</p>
                )}

                {activeTask.equivalence ? (
                  <div className="rwb-dhc-diff-box" data-onboarding-equivalence-summary="">
                    <div className="rwb-dhc-triage-row-head">
                      <span className="rwb-dhc-triage-row-title">{activeTask.equivalence.summary}</span>
                      <Badge tone={activeTask.equivalence.passed ? 'success' : 'danger'} size="sm">
                        {activeTask.equivalence.passed ? '等价通过' : '存在差异'}
                      </Badge>
                    </div>
                    {activeTask.equivalence.unit_scale_mismatches.length > 0 ? (
                      <div className="rwb-dhc-triage-list" data-onboarding-scale-mismatches="">
                        {activeTask.equivalence.unit_scale_mismatches.map((mm) => (
                          <div key={mm.canonical_field} className="rwb-dhc-diff-row">
                            <span className="rwb-dhc-mono">{mm.canonical_field}</span>
                            <span className="rwb-dhc-diff-before rwb-dhc-num">
                              实测：{mm.observed_value}
                            </span>
                            <span className="rwb-dhc-diff-after rwb-dhc-num">
                              金标：{mm.golden_value}
                              {mm.suspected_scale_ratio ? `（疑似 ${mm.suspected_scale_ratio}x 量级差）` : ''}
                            </span>
                          </div>
                        ))}
                      </div>
                    ) : null}
                  </div>
                ) : null}
              </section>

              {/* 3. Tiered Implementation Planner & L1–L4 Admission Gate Pills */}
              <section
                className="rwb-dhc-section"
                data-onboarding-l1-l4-gates=""
                aria-label="实现层级与 L1-L4 准入门"
              >
                <div className="rwb-dhc-section-head">
                  <h4 className="rwb-dhc-section-title">
                    <span>最小实现层级规划与 L1–L4 分层准入门</span>
                    {activeTask.implementation_plan ? (
                      <Badge tone="info" size="sm">
                        {TIER_LABELS[activeTask.implementation_plan.tier] || activeTask.implementation_plan.tier}
                      </Badge>
                    ) : null}
                  </h4>
                </div>
                {activeTask.implementation_plan ? (
                  <p className="rwb-dhc-subtitle">{activeTask.implementation_plan.rationale}</p>
                ) : null}
                {activeTask.verification ? (
                  <>
                    <div className="rwb-onb-gate-strip" data-onboarding-gate-pills="">
                      {activeTask.verification.gates.map((gate) => (
                        <div
                          key={gate.layer}
                          className="rwb-onb-gate-pill"
                          data-onboarding-gate={gate.layer}
                          data-gate-passed={String(gate.passed)}
                        >
                          <span className="rwb-dhc-mono">{gate.layer} · {gate.name}</span>
                          <Badge tone={gate.passed ? 'success' : 'danger'} size="sm">
                            {gate.passed ? 'PASS' : 'FAIL'}
                          </Badge>
                        </div>
                      ))}
                    </div>
                    <p className="rwb-dhc-subtitle" data-onboarding-admission-verdict="">
                      {activeTask.verification.summary}
                    </p>
                  </>
                ) : (
                  <p className="rwb-dhc-subtitle">尚未执行 L1–L4 分层准入验证。</p>
                )}
              </section>

              {/* 4. Ongoing Drift Monitor Alerts */}
              <section
                className="rwb-dhc-section"
                data-onboarding-drift-alerts=""
                aria-label="持续漂移监测告警"
              >
                <div className="rwb-dhc-section-head">
                  <h4 className="rwb-dhc-section-title">
                    <span>持续漂移监测告警</span>
                    <span className="rwb-dhc-section-meta rwb-dhc-num">
                      {activeTask.open_drift_alerts_count} 条未处理
                    </span>
                  </h4>
                </div>
                {activeTask.drift_alerts.length === 0 ? (
                  <p className="rwb-dhc-subtitle">当前无结构破坏、缺失字段、空值飙升、延迟异常或单位突变告警。</p>
                ) : (
                  <div className="rwb-dhc-triage-list">
                    {activeTask.drift_alerts.map((alert) => (
                      <div
                        key={alert.alert_id}
                        className="rwb-dhc-triage-row"
                        data-onboarding-drift-alert={alert.alert_id}
                        data-drift-type={alert.drift_type}
                      >
                        <div className="rwb-dhc-triage-row-copy">
                          <div className="rwb-dhc-triage-row-head">
                            <span className="rwb-dhc-triage-row-title">{alert.summary}</span>
                            <Badge tone={severityTone(alert.severity)} size="sm">
                              {alert.severity}
                            </Badge>
                            <Badge tone="neutral" size="sm">
                              {alert.drift_type}
                            </Badge>
                            <Badge tone={alert.auto_repair_eligible ? 'info' : 'warning'} size="sm">
                              {alert.auto_repair_eligible ? '可授权内修复' : '需人工复核'}
                            </Badge>
                          </div>
                          <p className="rwb-dhc-triage-row-detail">
                            建议处置：{alert.recommended_action}
                          </p>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </section>

              {/* 5. Explicit Long-Term Default-Source Approval Gate (R1 Option C) */}
              <section
                className="rwb-dhc-section"
                data-onboarding-default-approval=""
                aria-label="长期默认数据源显式审批"
              >
                <div className="rwb-dhc-section-head">
                  <h4 className="rwb-dhc-section-title">
                    <span>长期默认数据源晋升审批（严禁自动晋升）</span>
                  </h4>
                </div>

                {activeTask.default_source_approval ? (
                  <div className="rwb-dhc-diff-box" data-onboarding-approved-record="">
                    <div className="rwb-dhc-triage-row-head">
                      <Badge tone="success" size="sm">
                        已显式批准晋升
                      </Badge>
                      <span className="rwb-dhc-mono">
                        {activeTask.default_source_approval.approval_id}
                      </span>
                    </div>
                    <p className="rwb-dhc-triage-row-detail">
                      审批人：{activeTask.default_source_approval.approved_by} · 时间：
                      {activeTask.default_source_approval.approved_at} · 理由：
                      {activeTask.default_source_approval.rationale}
                    </p>
                  </div>
                ) : activeTask.verification?.admitted_l4 ? (
                  <div className="rwb-dhc-diff-box" data-onboarding-approval-form="">
                    <p className="rwb-dhc-subtitle">
                      该来源已通过 L4 准入并自动参与适用场景选源；如需将其设为长期默认源，必须由用户明确勾选确认并填写审批理由。
                    </p>
                    <input
                      type="text"
                      className="rwb-input"
                      value={approvalRationale}
                      onChange={(e) => setApprovalRationale(e.target.value)}
                      placeholder="填写设为长期默认数据源的依据与影响评估…"
                      aria-label="长期默认源审批理由"
                      data-onboarding-approval-rationale=""
                    />
                    <label className="rwb-onb-check-label">
                      <input
                        type="checkbox"
                        checked={explicitChecked}
                        onChange={(e) => setExplicitChecked(e.target.checked)}
                        data-onboarding-explicit-checkbox=""
                      />
                      <span>我已核对 L1–L4 验证结果与口径差异，显式批准将其晋升为长期默认数据源</span>
                    </label>
                    <div className="rwb-dhc-head-actions">
                      <Button
                        variant="primary"
                        size="sm"
                        pending={busyAction === `promote:${activeTask.task_id}`}
                        disabled={!explicitChecked || !approvalRationale.trim()}
                        onClick={() => void handleApproveDefault(activeTask.task_id)}
                        data-onboarding-approve-default-btn=""
                      >
                        显式批准晋升默认源
                      </Button>
                    </div>
                  </div>
                ) : (
                  <p className="rwb-dhc-subtitle" data-onboarding-approval-locked="">
                    须先解决全部阻塞性待决事项并通过 L4 准入后，方可提交长期默认数据源显式审批。
                  </p>
                )}
              </section>
            </div>
          ) : null}
        </div>
      )}
    </section>
  );
}
