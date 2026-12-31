/**
 * Pillar 3 — Today Command Deck (`#/today`)
 * Q39, Q56, Q217–Q224, Q329–Q336, Q581
 *
 * V3 Ultra-Minimalist Institutional Editorial UI:
 * - Zero pills/capsules, zero decorative dots, zero boxy GlassCard wrappers
 * - Pure-text underline switchers for reading depth (1m / 5m / deep),
 *   cadence (daily / weekly / monthly), and available time (15 / 30 / 60 min)
 * - 4-KPI horizontal strip with tabular-nums and zero vertical dividers
 * - Exact 4 fixed zones (重要风险 / 关键变化 / 等我决定 / 待续工作) + 检查盲区 disclosure
 */

import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { Button, RefreshButton, StateView, StatusBanner } from '../components';
import { ShellIcon } from '../icons';
import '../styles/rsi600-today.css';

export type ReadingDepth = '1m' | '5m' | 'deep';
export type ResearchCadence = 'daily' | 'weekly' | 'monthly';
export type AvailableMinutesOption = 15 | 30 | 60;
export type DecisionCategory =
  | 'risk_override'
  | 'research_promotion'
  | 'simulation_approval'
  | 'ambiguity_resolution'
  | 'forecast_settlement'
  | 'budget_exception';
export type DecisionResolutionStatus = 'approved' | 'deferred' | 'rejected' | 'need_evidence';

export interface ImpactedLink {
  kind: string;
  id: string;
  label: string;
  href: string;
}

export interface EventActionItem {
  action_id: string;
  label: string;
  owner_hint: string;
  href: string;
  status: string;
}

export interface ReadingLayerView {
  depth: ReadingDepth;
  as_of: string;
  status: string;
  summary: string;
  brief?: string;
  evidence?: unknown;
}

export interface CriticalRiskItem {
  id: string;
  severity: 'critical' | 'high' | 'medium' | 'low' | string;
  category: string;
  title: string;
  summary_1m: string;
  brief_5m: string;
  deep_evidence: unknown;
  reading_view?: ReadingLayerView;
  as_of: string;
  status: string;
  source: string;
  estimated_minutes?: number;
  href?: string;
}

export interface CoverageBlindSpot {
  source: string;
  code: string;
  severity: 'warning' | 'info' | string;
  message: string;
  remediation_href?: string;
}

export interface MergedChangeEvent {
  event_id: string;
  source_event_key: string;
  version_hash: string;
  revision_count: number;
  merge_count: number;
  source_name: string;
  category: string;
  severity: string;
  title: string;
  summary_1m: string;
  brief_5m: string;
  deep_evidence: unknown;
  reading_view?: ReadingLayerView;
  as_of: string;
  status: string;
  impacted_links: ImpactedLink[];
  action_items: EventActionItem[];
  material_revision_note: string;
  resurfaced: boolean;
}

export interface DecisionAuditEntry {
  audit_id: string;
  decision_id: string;
  from_status: string;
  to_status: string;
  rationale: string;
  restart_condition: string;
  actor: string;
  resolved_at: string;
}

export interface PendingDecisionItem {
  decision_id: string;
  category: DecisionCategory | string;
  title: string;
  summary_1m: string;
  brief_5m: string;
  deep_evidence: unknown;
  reading_view?: ReadingLayerView;
  as_of: string;
  priority_rank: number;
  hard_risk_level: number;
  estimated_minutes: number;
  deadline_at: string | null;
  overdue: boolean;
  default_consequence: string;
  restart_condition: string;
  impacted_links: ImpactedLink[];
  status: string;
  audit_log: DecisionAuditEntry[];
}

export interface ContinueWorkItem {
  id: string;
  kind: 'checkpoint' | 'draft' | 'forecast' | string;
  work_kind: string;
  work_ref_id: string;
  title: string;
  summary: string;
  context_note?: string;
  next_action?: string;
  as_of: string;
  status: string;
  estimated_minutes: number;
  href: string;
}

export interface TimeBudgetPlan {
  available_minutes: number;
  buffer_minutes: number;
  usable_minutes: number;
  planned_minutes: number;
  remaining_minutes: number;
  fits_all: boolean;
  scheduled_now: Array<{
    item_id: string;
    zone: string;
    title: string;
    estimated_minutes: number;
  }>;
  deferred_items: Array<{
    item_id: string;
    zone: string;
    title: string;
    estimated_minutes: number;
    defer_reason: string;
  }>;
}

export interface CadenceSummary {
  cadence: ResearchCadence;
  label: string;
  focus_label: string;
  review_order: string[];
  core_questions: string[];
  metrics: Record<string, number | null>;
}

export interface TodayCommandDeckData {
  owner: string;
  as_of: string;
  session_slot: string;
  cadence: ResearchCadence;
  reading_depth: ReadingDepth;
  available_minutes: number;
  kpis: {
    critical_risks_count: number;
    key_changes_count: number;
    awaiting_decisions_count: number;
    continue_work_count: number;
    blind_spots_count: number;
    merged_duplicates_count: number;
  };
  zones: {
    critical_risks: {
      zone_key: 'critical_risks';
      title: string;
      count: number;
      items: CriticalRiskItem[];
      coverage_blind_spots: CoverageBlindSpot[];
    };
    key_changes: {
      zone_key: 'key_changes';
      title: string;
      count: number;
      merged_duplicate_count: number;
      resurfaced_count: number;
      items: MergedChangeEvent[];
    };
    awaiting_my_decision: {
      zone_key: 'awaiting_my_decision';
      title: string;
      count: number;
      items: PendingDecisionItem[];
      resolved_recent: PendingDecisionItem[];
    };
    continue_work: {
      zone_key: 'continue_work';
      title: string;
      count: number;
      checkpoint_count: number;
      draft_count: number;
      items: ContinueWorkItem[];
    };
  };
  coverage_blind_spots: CoverageBlindSpot[];
  cadence_summary: CadenceSummary;
  time_budget_plan: TimeBudgetPlan;
}

export interface TodayCommandDeckProps {
  initialData?: TodayCommandDeckData | null;
  fetchJson?: <T>(path: string, init?: RequestInit) => Promise<T>;
  onNavigate?: (href: string) => void;
}

export interface DecisionCreateFormState {
  category: DecisionCategory;
  title: string;
  summary_1m: string;
  brief_5m: string;
  deadline_at: string;
  default_consequence: string;
  restart_condition: string;
  estimated_minutes: string;
  hard_risk_level: string;
}

export interface DecisionResolveFormState {
  status: DecisionResolutionStatus;
  rationale: string;
  restart_condition: string;
}

export const READING_DEPTH_OPTIONS: ReadonlyArray<{ value: ReadingDepth; label: string }> = [
  { value: '1m', label: '1分钟速览' },
  { value: '5m', label: '5分钟简报' },
  { value: 'deep', label: '深入查证' },
];

export const CADENCE_OPTIONS: ReadonlyArray<{ value: ResearchCadence; label: string }> = [
  { value: 'daily', label: '日度' },
  { value: 'weekly', label: '周度' },
  { value: 'monthly', label: '月度' },
];

export const TIME_BUDGET_OPTIONS: ReadonlyArray<{ value: AvailableMinutesOption; label: string }> = [
  { value: 15, label: '15分' },
  { value: 30, label: '30分' },
  { value: 60, label: '60分' },
];

export const DECISION_CATEGORY_LABELS: Record<string, string> = {
  risk_override: '风控覆写',
  research_promotion: '研究晋级',
  simulation_approval: '模拟审批',
  ambiguity_resolution: '口径裁决',
  forecast_settlement: '预测核销',
  budget_exception: '预算例外',
};

export const DECISION_ACTION_LABELS: ReadonlyArray<{
  status: DecisionResolutionStatus;
  label: string;
  tone: 'primary' | 'neutral' | 'danger';
}> = [
  { status: 'approved', label: '批准', tone: 'primary' },
  { status: 'deferred', label: '暂缓', tone: 'neutral' },
  { status: 'need_evidence', label: '退回补证', tone: 'neutral' },
  { status: 'rejected', label: '拒绝', tone: 'danger' },
];

const SESSION_SLOT_LABELS: Record<string, string> = {
  pre_market: '盘前',
  intraday: '盘中',
  post_market: '盘后',
  evening: '晚间复盘',
};

export function sanitizeHref(raw: string | undefined | null): string {
  if (!raw || typeof raw !== 'string') return '';
  const trimmed = raw.trim();
  if (!trimmed) return '';
  const lowered = trimmed.toLowerCase();
  if (
    lowered.startsWith('#/') ||
    lowered.startsWith('/') ||
    lowered.startsWith('http://') ||
    lowered.startsWith('https://')
  ) {
    return trimmed;
  }
  return '';
}

export function buildCommandDeckPath(params: {
  cadence: ResearchCadence;
  depth: ReadingDepth;
  availableMinutes: number;
  sessionSlot?: string;
}): string {
  const query = new URLSearchParams();
  query.set('cadence', params.cadence);
  query.set('depth', params.depth);
  query.set('available_minutes', String(params.availableMinutes));
  if (params.sessionSlot && params.sessionSlot !== 'auto') {
    query.set('session_slot', params.sessionSlot);
  }
  return `/api/research/rsi-today/command-deck?${query.toString()}`;
}

export function buildDecisionResolvePath(decisionId: string): string {
  return `/api/research/rsi-today/decisions/${encodeURIComponent(decisionId)}/resolve`;
}

export function formatAsOfShort(raw: string | null | undefined): string {
  if (!raw || typeof raw !== 'string') return '--';
  const trimmed = raw.trim();
  if (!trimmed) return '--';
  if (trimmed.length >= 16 && trimmed.includes('T')) {
    return `${trimmed.slice(0, 10)} ${trimmed.slice(11, 16)}`;
  }
  return trimmed.slice(0, 16);
}

export function selectReadingBody(
  item: {
    summary_1m: string;
    brief_5m: string;
    deep_evidence: unknown;
    as_of: string;
    status: string;
    reading_view?: ReadingLayerView;
  },
  depth: ReadingDepth,
): {
  summary: string;
  brief: string | null;
  evidenceText: string | null;
  asOf: string;
  status: string;
} {
  const asOf = item.reading_view?.as_of || item.as_of;
  const status = item.reading_view?.status || item.status;
  const summary = item.reading_view?.summary || item.summary_1m;
  const brief =
    depth === '5m' || depth === 'deep'
      ? item.reading_view?.brief || item.brief_5m || null
      : null;
  let evidenceText: string | null = null;
  if (depth === 'deep') {
    const rawEvidence =
      item.reading_view?.evidence !== undefined ? item.reading_view.evidence : item.deep_evidence;
    if (rawEvidence !== null && rawEvidence !== undefined) {
      if (typeof rawEvidence === 'string') {
        evidenceText = rawEvidence.trim() || null;
      } else if (typeof rawEvidence === 'object') {
        const serialized = JSON.stringify(rawEvidence, null, 2);
        evidenceText = serialized && serialized !== '{}' && serialized !== '[]' ? serialized : null;
      } else {
        evidenceText = String(rawEvidence);
      }
    }
  }
  return { summary, brief, evidenceText, asOf, status };
}

export function validateDecisionCreateForm(
  form: DecisionCreateFormState,
): { ok: true; payload: Record<string, unknown> } | { ok: false; error: string } {
  const title = form.title.trim();
  if (!title) return { ok: false, error: '请填写待决事项标题。' };
  const summary1m = form.summary_1m.trim();
  if (!summary1m) return { ok: false, error: '请填写 1 分钟速览摘要。' };

  const estParsed = Number(form.estimated_minutes.trim() || '5');
  if (!Number.isInteger(estParsed) || estParsed < 1 || estParsed > 240) {
    return { ok: false, error: '预计耗时须为 1–240 分钟的整数。' };
  }

  const riskParsed = Number(form.hard_risk_level.trim() || '1');
  if (!Number.isInteger(riskParsed) || riskParsed < 0 || riskParsed > 3) {
    return { ok: false, error: '硬风险等级须为 0–3 的整数。' };
  }

  const payload: Record<string, unknown> = {
    category: form.category,
    title,
    summary_1m: summary1m,
    brief_5m: form.brief_5m.trim() || summary1m,
    default_consequence: form.default_consequence.trim(),
    restart_condition: form.restart_condition.trim(),
    estimated_minutes: estParsed,
    hard_risk_level: riskParsed,
  };
  if (form.deadline_at.trim()) {
    payload.deadline_at = form.deadline_at.trim();
  }
  return { ok: true, payload };
}

export function validateDecisionResolveForm(
  form: DecisionResolveFormState,
): { ok: true; payload: Record<string, unknown> } | { ok: false; error: string } {
  const rationale = form.rationale.trim();
  if (!rationale) {
    return { ok: false, error: '请填写决策依据（rationale），该记录将写入不可变审计日志。' };
  }
  const payload: Record<string, unknown> = {
    status: form.status,
    rationale,
  };
  if (form.restart_condition.trim()) {
    payload.restart_condition = form.restart_condition.trim();
  }
  return { ok: true, payload };
}

function createInitialDecisionForm(): DecisionCreateFormState {
  return {
    category: 'research_promotion',
    title: '',
    summary_1m: '',
    brief_5m: '',
    deadline_at: '',
    default_consequence: '',
    restart_condition: '',
    estimated_minutes: '10',
    hard_risk_level: '1',
  };
}

async function defaultFetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const method = (init?.method ?? 'GET').toUpperCase();
  const headers = new Headers(init?.headers ?? {});
  if (!headers.has('Accept')) headers.set('Accept', 'application/json');
  if (method !== 'GET' && method !== 'HEAD') {
    if (!headers.has('Content-Type')) headers.set('Content-Type', 'application/json');
    if (!headers.has('X-Research-User-Action')) headers.set('X-Research-User-Action', '?1');
  }
  const response = await globalThis.fetch(path, {
    credentials: 'same-origin',
    ...init,
    headers,
  });
  const text = await response.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = null;
    }
  }
  if (!response.ok) {
    const detail =
      parsed && typeof parsed === 'object' && 'detail' in parsed
        ? String((parsed as { detail: unknown }).detail)
        : `请求失败 (${response.status})`;
    throw new Error(detail);
  }
  return parsed as T;
}

export function TodayCommandDeck({
  initialData = null,
  fetchJson,
  onNavigate,
}: TodayCommandDeckProps) {
  const requestJson = fetchJson ?? defaultFetchJson;
  const [depth, setDepth] = useState<ReadingDepth>(initialData?.reading_depth ?? '1m');
  const [cadence, setCadence] = useState<ResearchCadence>(initialData?.cadence ?? 'daily');
  const [availableMinutes, setAvailableMinutes] = useState<AvailableMinutesOption>(
    initialData?.available_minutes === 15 || initialData?.available_minutes === 60
      ? initialData.available_minutes
      : 30,
  );
  const [deck, setDeck] = useState<TodayCommandDeckData | null>(initialData);
  const [loading, setLoading] = useState<boolean>(initialData === null);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [noticeMessage, setNoticeMessage] = useState<string | null>(null);

  const [composerOpen, setComposerOpen] = useState<boolean>(false);
  const [decisionForm, setDecisionForm] = useState<DecisionCreateFormState>(() =>
    createInitialDecisionForm(),
  );
  const [submittingDecision, setSubmittingDecision] = useState<boolean>(false);

  const [activeResolveId, setActiveResolveId] = useState<string | null>(null);
  const [resolveForm, setResolveForm] = useState<DecisionResolveFormState>({
    status: 'approved',
    rationale: '',
    restart_condition: '',
  });
  const [submittingResolve, setSubmittingResolve] = useState<boolean>(false);
  const [resumingCheckpointId, setResumingCheckpointId] = useState<string | null>(null);

  const loadedOnceRef = useRef<boolean>(initialData !== null);
  const mountedRef = useRef<boolean>(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const loadDeck = useCallback(
    async (opts?: {
      nextCadence?: ResearchCadence;
      nextDepth?: ReadingDepth;
      nextMinutes?: AvailableMinutesOption;
      silent?: boolean;
    }) => {
      const targetCadence = opts?.nextCadence ?? cadence;
      const targetDepth = opts?.nextDepth ?? depth;
      const targetMinutes = opts?.nextMinutes ?? availableMinutes;
      if (!loadedOnceRef.current && !opts?.silent) {
        setLoading(true);
      } else {
        setRefreshing(true);
      }
      setErrorMessage(null);
      try {
        const path = buildCommandDeckPath({
          cadence: targetCadence,
          depth: targetDepth,
          availableMinutes: targetMinutes,
        });
        const data = await requestJson<TodayCommandDeckData>(path);
        if (!mountedRef.current) return;
        loadedOnceRef.current = true;
        setDeck(data);
      } catch (err) {
        if (!mountedRef.current) return;
        setErrorMessage(err instanceof Error ? err.message : '今日指挥台加载失败，请重试。');
      } finally {
        if (mountedRef.current) {
          setLoading(false);
          setRefreshing(false);
        }
      }
    },
    [availableMinutes, cadence, depth, requestJson],
  );

  useEffect(() => {
    if (initialData !== null) return;
    void loadDeck();
  }, [initialData, loadDeck]);

  const handleDepthChange = (nextDepth: ReadingDepth) => {
    setDepth(nextDepth);
    if (initialData === null) {
      void loadDeck({ nextDepth, silent: true });
    }
  };

  const handleCadenceChange = (nextCadence: ResearchCadence) => {
    setCadence(nextCadence);
    if (initialData === null) {
      void loadDeck({ nextCadence, silent: true });
    }
  };

  const handleMinutesChange = (nextMinutes: AvailableMinutesOption) => {
    setAvailableMinutes(nextMinutes);
    if (initialData === null) {
      void loadDeck({ nextMinutes, silent: true });
    }
  };

  const handleCreateDecision = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const validation = validateDecisionCreateForm(decisionForm);
    if (!validation.ok) {
      setErrorMessage(validation.error);
      return;
    }
    setSubmittingDecision(true);
    setErrorMessage(null);
    try {
      await requestJson('/api/research/rsi-today/decisions', {
        method: 'POST',
        body: JSON.stringify(validation.payload),
      });
      if (!mountedRef.current) return;
      setDecisionForm(createInitialDecisionForm());
      setComposerOpen(false);
      setNoticeMessage('已登记独立待决事项，并按风险与期限重新排序。');
      await loadDeck({ silent: true });
    } catch (err) {
      if (!mountedRef.current) return;
      setErrorMessage(err instanceof Error ? err.message : '登记待决失败，请重试。');
    } finally {
      if (mountedRef.current) setSubmittingDecision(false);
    }
  };

  const handleStartResolve = (decisionId: string, status: DecisionResolutionStatus) => {
    setActiveResolveId(decisionId);
    setResolveForm({ status, rationale: '', restart_condition: '' });
    setErrorMessage(null);
  };

  const handleSubmitResolve = async (decisionId: string) => {
    const validation = validateDecisionResolveForm(resolveForm);
    if (!validation.ok) {
      setErrorMessage(validation.error);
      return;
    }
    setSubmittingResolve(true);
    setErrorMessage(null);
    try {
      await requestJson(buildDecisionResolvePath(decisionId), {
        method: 'POST',
        body: JSON.stringify(validation.payload),
      });
      if (!mountedRef.current) return;
      setActiveResolveId(null);
      setResolveForm({ status: 'approved', rationale: '', restart_condition: '' });
      setNoticeMessage('审批意见已写入不可变审计日志。');
      await loadDeck({ silent: true });
    } catch (err) {
      if (!mountedRef.current) return;
      setErrorMessage(err instanceof Error ? err.message : '提交审批失败，请重试。');
    } finally {
      if (mountedRef.current) setSubmittingResolve(false);
    }
  };

  const handleResumeCheckpoint = async (item: ContinueWorkItem) => {
    if (item.kind !== 'checkpoint') {
      const safe = sanitizeHref(item.href);
      if (safe && onNavigate) onNavigate(safe);
      return;
    }
    setResumingCheckpointId(item.id);
    setErrorMessage(null);
    try {
      await requestJson('/api/research/rsi-today/checkpoints', {
        method: 'POST',
        body: JSON.stringify({ action: 'resume', checkpoint_id: item.id }),
      });
      if (!mountedRef.current) return;
      setNoticeMessage(`已恢复中断工作点「${item.title}」。`);
      const safe = sanitizeHref(item.href);
      if (safe && onNavigate) onNavigate(safe);
      await loadDeck({ silent: true });
    } catch (err) {
      if (!mountedRef.current) return;
      setErrorMessage(err instanceof Error ? err.message : '恢复中断工作点失败。');
    } finally {
      if (mountedRef.current) setResumingCheckpointId(null);
    }
  };

  const riskZone = deck?.zones.critical_risks;
  const changeZone = deck?.zones.key_changes;
  const decisionZone = deck?.zones.awaiting_my_decision;
  const continueZone = deck?.zones.continue_work;
  const blindSpots = deck?.coverage_blind_spots ?? riskZone?.coverage_blind_spots ?? [];
  const slotLabel = deck ? SESSION_SLOT_LABELS[deck.session_slot] || deck.session_slot : '';

  return (
    <section
      className="rsi600-today-deck"
      data-rsi600-today-deck="1"
      aria-label="今日投研指挥台"
    >
      <header className="rsi600-today-header">
        <div className="rsi600-today-title-group">
          <h1 className="rsi600-today-title">今日投研指挥台</h1>
          <p className="rsi600-today-meta">
            {deck
              ? `${slotLabel} · 截至 ${formatAsOfShort(deck.as_of)} · ${deck.cadence_summary.focus_label}`
              : '四大固定指挥区 · 先风险后变化 · 独立审批流'}
          </p>
        </div>

        <div className="rsi600-today-controls">
          <div className="rsi600-today-switcher-group">
            <span className="rsi600-today-switcher-label">阅读</span>
            <div className="rsi600-today-tabs" role="tablist" aria-label="阅读深度">
              {READING_DEPTH_OPTIONS.map((opt) => (
                <button
                  key={opt.value}
                  type="button"
                  role="tab"
                  className="rsi600-today-tab"
                  aria-selected={depth === opt.value}
                  data-depth-tab={opt.value}
                  onClick={() => handleDepthChange(opt.value)}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          <div className="rsi600-today-switcher-group">
            <span className="rsi600-today-switcher-label">节奏</span>
            <div className="rsi600-today-tabs" role="tablist" aria-label="投研节奏">
              {CADENCE_OPTIONS.map((opt) => (
                <button
                  key={opt.value}
                  type="button"
                  role="tab"
                  className="rsi600-today-tab"
                  aria-selected={cadence === opt.value}
                  data-cadence-tab={opt.value}
                  onClick={() => handleCadenceChange(opt.value)}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          <div className="rsi600-today-switcher-group">
            <span className="rsi600-today-switcher-label">时长</span>
            <div className="rsi600-today-tabs" role="group" aria-label="可用时长预算">
              {TIME_BUDGET_OPTIONS.map((opt) => (
                <button
                  key={opt.value}
                  type="button"
                  className="rsi600-today-tab"
                  aria-pressed={availableMinutes === opt.value}
                  data-minutes-option={opt.value}
                  onClick={() => handleMinutesChange(opt.value)}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          <div className="rsi600-today-header-actions">
            <Button
              size="sm"
              variant="primary"
              data-today-new-decision=""
              onClick={() => setComposerOpen((prev) => !prev)}
            >
              <ShellIcon name="plus" />
              <span>登记待决</span>
            </Button>
            <RefreshButton
              size="sm"
              loading={refreshing}
              label="刷新"
              onClick={() => {
                void loadDeck({ silent: true });
              }}
            />
          </div>
        </div>
      </header>

      {errorMessage ? (
        <StatusBanner
          tone="danger"
          actions={
            <Button size="sm" variant="ghost" onClick={() => setErrorMessage(null)}>
              关闭
            </Button>
          }
        >
          {errorMessage}
        </StatusBanner>
      ) : null}

      {noticeMessage ? (
        <StatusBanner
          tone="info"
          actions={
            <Button size="sm" variant="ghost" onClick={() => setNoticeMessage(null)}>
              关闭
            </Button>
          }
        >
          {noticeMessage}
        </StatusBanner>
      ) : null}

      {composerOpen ? (
        <form className="rsi600-today-composer" onSubmit={handleCreateDecision}>
          <div className="rsi600-today-composer-head">
            <h2 className="rsi600-today-composer-title">登记独立待决事项</h2>
            <Button size="sm" variant="ghost" onClick={() => setComposerOpen(false)}>
              取消
            </Button>
          </div>
          <div className="rsi600-today-form-grid">
            <label className="rsi600-today-field">
              <span className="rsi600-today-field-label">类别</span>
              <select
                className="rsi600-today-select"
                value={decisionForm.category}
                onChange={(e) =>
                  setDecisionForm((prev) => ({
                    ...prev,
                    category: e.target.value as DecisionCategory,
                  }))
                }
              >
                {Object.entries(DECISION_CATEGORY_LABELS).map(([val, label]) => (
                  <option key={val} value={val}>
                    {label}
                  </option>
                ))}
              </select>
            </label>

            <label className="rsi600-today-field">
              <span className="rsi600-today-field-label">硬风险等级 (0-3)</span>
              <input
                type="number"
                min={0}
                max={3}
                className="rsi600-today-input"
                value={decisionForm.hard_risk_level}
                onChange={(e) =>
                  setDecisionForm((prev) => ({ ...prev, hard_risk_level: e.target.value }))
                }
              />
            </label>

            <label className="rsi600-today-field">
              <span className="rsi600-today-field-label">预计耗时（分钟）</span>
              <input
                type="number"
                min={1}
                max={240}
                className="rsi600-today-input"
                value={decisionForm.estimated_minutes}
                onChange={(e) =>
                  setDecisionForm((prev) => ({ ...prev, estimated_minutes: e.target.value }))
                }
              />
            </label>

            <label className="rsi600-today-field">
              <span className="rsi600-today-field-label">截止时间（可选 ISO）</span>
              <input
                type="text"
                placeholder="2026-12-31T15:00:00Z"
                className="rsi600-today-input"
                value={decisionForm.deadline_at}
                onChange={(e) =>
                  setDecisionForm((prev) => ({ ...prev, deadline_at: e.target.value }))
                }
              />
            </label>

            <label className="rsi600-today-field rsi600-today-field-full">
              <span className="rsi600-today-field-label">事项标题</span>
              <input
                type="text"
                placeholder="例：放宽红利组合单行业敞口上限或触发降仓"
                className="rsi600-today-input"
                value={decisionForm.title}
                onChange={(e) =>
                  setDecisionForm((prev) => ({ ...prev, title: e.target.value }))
                }
              />
            </label>

            <label className="rsi600-today-field rsi600-today-field-full">
              <span className="rsi600-today-field-label">1分钟速览</span>
              <textarea
                placeholder="一句话说明核心冲突与待拍板事项"
                className="rsi600-today-textarea"
                value={decisionForm.summary_1m}
                onChange={(e) =>
                  setDecisionForm((prev) => ({ ...prev, summary_1m: e.target.value }))
                }
              />
            </label>

            <label className="rsi600-today-field">
              <span className="rsi600-today-field-label">默认后果</span>
              <input
                type="text"
                placeholder="逾期未决将自动冻结下游调仓"
                className="rsi600-today-input"
                value={decisionForm.default_consequence}
                onChange={(e) =>
                  setDecisionForm((prev) => ({ ...prev, default_consequence: e.target.value }))
                }
              />
            </label>

            <label className="rsi600-today-field">
              <span className="rsi600-today-field-label">重启条件</span>
              <input
                type="text"
                placeholder="补充年报现金流核对后重启"
                className="rsi600-today-input"
                value={decisionForm.restart_condition}
                onChange={(e) =>
                  setDecisionForm((prev) => ({ ...prev, restart_condition: e.target.value }))
                }
              />
            </label>
          </div>
          <div className="rsi600-today-form-foot">
            <Button size="sm" variant="ghost" onClick={() => setComposerOpen(false)}>
              取消
            </Button>
            <Button size="sm" variant="primary" type="submit" pending={submittingDecision}>
              保存
            </Button>
          </div>
        </form>
      ) : null}

      {loading && !deck ? (
        <StateView variant="loading" layout="cards" title="正在汇总今日投研指挥台" />
      ) : !deck ? (
        <StateView
          variant="error"
          title="今日指挥台暂不可用"
          action={
            <Button size="sm" variant="primary" onClick={() => void loadDeck()}>
              重试
            </Button>
          }
        >
          {errorMessage || '未能获取今日指挥台数据。'}
        </StateView>
      ) : (
        <>
          {/* 4-KPI Horizontal Strip */}
          <div className="rsi600-today-kpi-grid" aria-label="核心指挥指标">
            <div className="rsi600-today-kpi">
              <span className="rsi600-today-kpi-label">重要风险</span>
              <span
                className={`rsi600-today-kpi-value${deck.kpis.critical_risks_count > 0 ? ' is-danger' : ''}`}
              >
                {deck.kpis.critical_risks_count}
              </span>
              <span className="rsi600-today-kpi-sub">
                检查盲区 {deck.kpis.blind_spots_count} 项
              </span>
            </div>

            <div className="rsi600-today-kpi">
              <span className="rsi600-today-kpi-label">合并变化</span>
              <span className="rsi600-today-kpi-value">{deck.kpis.key_changes_count}</span>
              <span className="rsi600-today-kpi-sub">
                吸收重复 {deck.kpis.merged_duplicates_count} 条
              </span>
            </div>

            <div className="rsi600-today-kpi">
              <span className="rsi600-today-kpi-label">等我决定</span>
              <span
                className={`rsi600-today-kpi-value${deck.kpis.awaiting_decisions_count > 0 ? ' is-warning' : ''}`}
              >
                {deck.kpis.awaiting_decisions_count}
              </span>
              <span className="rsi600-today-kpi-sub">按硬风险与期限排序</span>
            </div>

            <div className="rsi600-today-kpi">
              <span className="rsi600-today-kpi-label">待续工作</span>
              <span className="rsi600-today-kpi-value">{deck.kpis.continue_work_count}</span>
              <span className="rsi600-today-kpi-sub">
                恢复点 {continueZone?.checkpoint_count ?? 0} · 草稿 {continueZone?.draft_count ?? 0}
              </span>
            </div>
          </div>

          {/* Cadence Questions & Time Budget Summary */}
          <div className="rsi600-today-rhythm-strip">
            <div className="rsi600-today-rhythm-block">
              <h2 className="rsi600-today-eyebrow">
                {deck.cadence_summary.label} · {deck.cadence_summary.focus_label}
              </h2>
              <ul className="rsi600-today-question-list">
                {deck.cadence_summary.core_questions.map((question, idx) => (
                  <li key={idx} className="rsi600-today-question-item">
                    {idx + 1}. {question}
                  </li>
                ))}
              </ul>
            </div>

            <div className="rsi600-today-rhythm-block">
              <h2 className="rsi600-today-eyebrow">本次时长预算排期</h2>
              <p className="rsi600-today-budget-line">
                可用 {deck.time_budget_plan.available_minutes} 分（预留缓冲{' '}
                {deck.time_budget_plan.buffer_minutes} 分）· 安排{' '}
                {deck.time_budget_plan.scheduled_now.length} 项（共{' '}
                {deck.time_budget_plan.planned_minutes} 分）
              </p>
              {deck.time_budget_plan.deferred_items.length > 0 ? (
                <p className="rsi600-today-budget-deferred">
                  已显式顺延 {deck.time_budget_plan.deferred_items.length} 项：
                  {deck.time_budget_plan.deferred_items
                    .slice(0, 3)
                    .map((item) => item.title)
                    .join('、')}
                </p>
              ) : (
                <p className="rsi600-today-budget-line">当前高优事项均可在预算时长内完成。</p>
              )}
            </div>
          </div>

          {/* Exact 4 Fixed Command Zones */}
          <div className="rsi600-today-zones">
            {/* Zone 1: Critical Risks + Coverage Blind Spots */}
            <section className="rsi600-today-zone" data-zone="critical_risks" aria-label="重要风险">
              <div className="rsi600-today-zone-head">
                <h2 className="rsi600-today-zone-title">
                  <span>重要风险</span>
                  <span className="rsi600-today-zone-count">{riskZone?.count ?? 0}</span>
                </h2>
                <span className="rsi600-today-zone-sub">硬风险 · 急停 · 逾期</span>
              </div>

              {!riskZone || riskZone.items.length === 0 ? (
                <p className="rsi600-today-empty">当前无触发的硬风险、急停或逾期关键项。</p>
              ) : (
                <div className="rsi600-today-list">
                  {riskZone.items.map((item) => {
                    const reading = selectReadingBody(item, depth);
                    const safeHref = sanitizeHref(item.href);
                    return (
                      <article key={item.id} className="rsi600-today-item">
                        <div className="rsi600-today-item-head">
                          <h3 className="rsi600-today-item-title">{item.title}</h3>
                          <span className="rsi600-today-item-tags">
                            <span
                              className={
                                item.severity === 'critical'
                                  ? 'rsi600-today-tone-danger'
                                  : 'rsi600-today-tone-warning'
                              }
                            >
                              {item.severity === 'critical' ? '严重' : '高优'}
                            </span>
                            <span>{reading.status}</span>
                            <span>{formatAsOfShort(reading.asOf)}</span>
                          </span>
                        </div>
                        <p className="rsi600-today-item-summary">{reading.summary}</p>
                        {reading.brief && reading.brief !== reading.summary ? (
                          <p className="rsi600-today-item-brief">{reading.brief}</p>
                        ) : null}
                        {reading.evidenceText ? (
                          <pre className="rsi600-today-deep-box">{reading.evidenceText}</pre>
                        ) : null}
                        {safeHref ? (
                          <div className="rsi600-today-links">
                            <a
                              href={safeHref}
                              className="rsi600-today-link"
                              onClick={(e) => {
                                if (onNavigate) {
                                  e.preventDefault();
                                  onNavigate(safeHref);
                                }
                              }}
                            >
                              <span>直达排查</span>
                              <ShellIcon name="arrowRight" />
                            </a>
                          </div>
                        ) : null}
                      </article>
                    );
                  })}
                </div>
              )}

              {/* Explicit Q218 Coverage Blind Spots Disclosure */}
              <div className="rsi600-today-blindspots" data-blind-spots="1">
                <div className="rsi600-today-blindspots-head">
                  <ShellIcon name="info" />
                  <span>检查盲区</span>
                </div>
                {blindSpots.length === 0 ? (
                  <p className="rsi600-today-empty">全部已登记监控来源均已完成核验。</p>
                ) : (
                  blindSpots.map((spot, idx) => {
                    const safeHref = sanitizeHref(spot.remediation_href);
                    return (
                      <div key={`${spot.source}-${spot.code}-${idx}`} className="rsi600-today-blindspot-row">
                        <span>{spot.message}</span>
                        {safeHref ? (
                          <a href={safeHref} className="rsi600-today-link">
                            核对
                          </a>
                        ) : null}
                      </div>
                    );
                  })
                )}
              </div>
            </section>

            {/* Zone 2: Key Changes (Merged Events + Impact Fan-out) */}
            <section className="rsi600-today-zone" data-zone="key_changes" aria-label="关键变化">
              <div className="rsi600-today-zone-head">
                <h2 className="rsi600-today-zone-title">
                  <span>关键变化</span>
                  <span className="rsi600-today-zone-count">{changeZone?.count ?? 0}</span>
                </h2>
                <span className="rsi600-today-zone-sub">
                  已合并重复 {changeZone?.merged_duplicate_count ?? 0} · 实质修订{' '}
                  {changeZone?.resurfaced_count ?? 0}
                </span>
              </div>

              {!changeZone || changeZone.items.length === 0 ? (
                <p className="rsi600-today-empty">暂无同源合并变化事件。</p>
              ) : (
                <div className="rsi600-today-list">
                  {changeZone.items.map((ev) => {
                    const reading = selectReadingBody(ev, depth);
                    return (
                      <article key={ev.event_id} className="rsi600-today-item">
                        <div className="rsi600-today-item-head">
                          <h3 className="rsi600-today-item-title">{ev.title}</h3>
                          <span className="rsi600-today-item-tags">
                            {ev.resurfaced ? (
                              <span className="rsi600-today-tone-warning">
                                实质修订 v{ev.revision_count}
                              </span>
                            ) : null}
                            {ev.merge_count > 1 ? <span>合并 {ev.merge_count} 次</span> : null}
                            <span>{ev.source_name}</span>
                            <span>{formatAsOfShort(reading.asOf)}</span>
                          </span>
                        </div>
                        <p className="rsi600-today-item-summary">{reading.summary}</p>
                        {reading.brief && reading.brief !== reading.summary ? (
                          <p className="rsi600-today-item-brief">{reading.brief}</p>
                        ) : null}
                        {ev.material_revision_note ? (
                          <p className="rsi600-today-item-brief">修订说明：{ev.material_revision_note}</p>
                        ) : null}
                        {reading.evidenceText ? (
                          <pre className="rsi600-today-deep-box">{reading.evidenceText}</pre>
                        ) : null}
                        {ev.impacted_links.length > 0 ? (
                          <div className="rsi600-today-links">
                            {ev.impacted_links.map((lnk) => {
                              const safeHref = sanitizeHref(lnk.href);
                              return safeHref ? (
                                <a
                                  key={`${lnk.kind}:${lnk.id}`}
                                  href={safeHref}
                                  className="rsi600-today-link"
                                >
                                  {lnk.label}
                                </a>
                              ) : (
                                <span key={`${lnk.kind}:${lnk.id}`} className="rsi600-today-item-meta-row">
                                  {lnk.label}
                                </span>
                              );
                            })}
                          </div>
                        ) : null}
                        {ev.action_items.length > 0 ? (
                          <div className="rsi600-today-item-meta-row">
                            <span>独立待办：{ev.action_items.map((a) => a.label).join('；')}</span>
                          </div>
                        ) : null}
                      </article>
                    );
                  })}
                </div>
              )}
            </section>

            {/* Zone 3: Awaiting My Decision (Independent Approval Flow) */}
            <section
              className="rsi600-today-zone"
              data-zone="awaiting_my_decision"
              aria-label="等我决定"
            >
              <div className="rsi600-today-zone-head">
                <h2 className="rsi600-today-zone-title">
                  <span>等我决定</span>
                  <span className="rsi600-today-zone-count">{decisionZone?.count ?? 0}</span>
                </h2>
                <span className="rsi600-today-zone-sub">每项独立审批 · 写审计日志</span>
              </div>

              {!decisionZone || decisionZone.items.length === 0 ? (
                <p className="rsi600-today-empty">当前无待拍板的独立决定项。</p>
              ) : (
                <div className="rsi600-today-list">
                  {decisionZone.items.map((dec) => {
                    const reading = selectReadingBody(dec, depth);
                    const isResolving = activeResolveId === dec.decision_id;
                    return (
                      <article
                        key={dec.decision_id}
                        className="rsi600-today-item"
                        data-decision-id={dec.decision_id}
                      >
                        <div className="rsi600-today-item-head">
                          <h3 className="rsi600-today-item-title">{dec.title}</h3>
                          <span className="rsi600-today-item-tags">
                            <span>{DECISION_CATEGORY_LABELS[dec.category] || dec.category}</span>
                            {dec.overdue ? (
                              <span className="rsi600-today-tone-danger">已逾期</span>
                            ) : dec.deadline_at ? (
                              <span>截止 {formatAsOfShort(dec.deadline_at)}</span>
                            ) : null}
                            <span>约 {dec.estimated_minutes} 分</span>
                          </span>
                        </div>

                        <p className="rsi600-today-item-summary">{reading.summary}</p>
                        {reading.brief && reading.brief !== reading.summary ? (
                          <p className="rsi600-today-item-brief">{reading.brief}</p>
                        ) : null}
                        {reading.evidenceText ? (
                          <pre className="rsi600-today-deep-box">{reading.evidenceText}</pre>
                        ) : null}

                        <div className="rsi600-today-item-meta-row">
                          <span>默认后果：{dec.default_consequence}</span>
                          {dec.restart_condition ? (
                            <span>重启条件：{dec.restart_condition}</span>
                          ) : null}
                          <span>口径 {formatAsOfShort(reading.asOf)}</span>
                        </div>

                        <div className="rsi600-today-decision-actions">
                          {DECISION_ACTION_LABELS.map((act) => (
                            <button
                              key={act.status}
                              type="button"
                              className={`rsi600-today-action-link${
                                act.tone === 'primary'
                                  ? ' is-primary'
                                  : act.tone === 'danger'
                                    ? ' is-danger'
                                    : ''
                              }`}
                              data-decision-action={act.status}
                              onClick={() => handleStartResolve(dec.decision_id, act.status)}
                            >
                              {act.label}
                            </button>
                          ))}
                        </div>

                        {isResolving ? (
                          <div className="rsi600-today-resolve-box">
                            <label className="rsi600-today-field">
                              <span className="rsi600-today-field-label">
                                审批依据（
                                {DECISION_ACTION_LABELS.find((a) => a.status === resolveForm.status)
                                  ?.label ?? resolveForm.status}
                                ）
                              </span>
                              <input
                                type="text"
                                className="rsi600-today-input"
                                placeholder="填写本次决定的核心依据与约束"
                                value={resolveForm.rationale}
                                onChange={(e) =>
                                  setResolveForm((prev) => ({ ...prev, rationale: e.target.value }))
                                }
                              />
                            </label>
                            {resolveForm.status === 'deferred' ||
                            resolveForm.status === 'need_evidence' ? (
                              <label className="rsi600-today-field">
                                <span className="rsi600-today-field-label">重启条件（可选覆盖）</span>
                                <input
                                  type="text"
                                  className="rsi600-today-input"
                                  placeholder="满足何种新证据或时间窗口后重新提交"
                                  value={resolveForm.restart_condition}
                                  onChange={(e) =>
                                    setResolveForm((prev) => ({
                                      ...prev,
                                      restart_condition: e.target.value,
                                    }))
                                  }
                                />
                              </label>
                            ) : null}
                            <div className="rsi600-today-resolve-foot">
                              <Button
                                size="sm"
                                variant="ghost"
                                onClick={() => setActiveResolveId(null)}
                              >
                                取消
                              </Button>
                              <Button
                                size="sm"
                                variant="primary"
                                pending={submittingResolve}
                                onClick={() => void handleSubmitResolve(dec.decision_id)}
                              >
                                提交
                              </Button>
                            </div>
                          </div>
                        ) : null}
                      </article>
                    );
                  })}
                </div>
              )}
            </section>

            {/* Zone 4: Continue Work (Interrupt Checkpoints & Active Drafts) */}
            <section className="rsi600-today-zone" data-zone="continue_work" aria-label="待续工作">
              <div className="rsi600-today-zone-head">
                <h2 className="rsi600-today-zone-title">
                  <span>待续工作</span>
                  <span className="rsi600-today-zone-count">{continueZone?.count ?? 0}</span>
                </h2>
                <span className="rsi600-today-zone-sub">一键续接中断上下文与草稿</span>
              </div>

              {!continueZone || continueZone.items.length === 0 ? (
                <p className="rsi600-today-empty">暂无中断恢复点或待续研究草稿。</p>
              ) : (
                <div className="rsi600-today-list">
                  {continueZone.items.map((item) => {
                    const safeHref = sanitizeHref(item.href);
                    return (
                      <article key={item.id} className="rsi600-today-item">
                        <div className="rsi600-today-item-head">
                          <h3 className="rsi600-today-item-title">{item.title}</h3>
                          <span className="rsi600-today-item-tags">
                            <span>
                              {item.kind === 'checkpoint'
                                ? '中断恢复点'
                                : item.kind === 'forecast'
                                  ? '到期预测'
                                  : '研究草稿'}
                            </span>
                            <span>约 {item.estimated_minutes} 分</span>
                            <span>{formatAsOfShort(item.as_of)}</span>
                          </span>
                        </div>
                        <p className="rsi600-today-item-summary">{item.summary}</p>
                        {item.context_note && item.context_note !== item.summary ? (
                          <p className="rsi600-today-item-brief">{item.context_note}</p>
                        ) : null}
                        <div className="rsi600-today-decision-actions">
                          {item.kind === 'checkpoint' ? (
                            <Button
                              size="sm"
                              variant="primary"
                              pending={resumingCheckpointId === item.id}
                              onClick={() => void handleResumeCheckpoint(item)}
                            >
                              <span>继续</span>
                              <ShellIcon name="arrowRight" />
                            </Button>
                          ) : safeHref ? (
                            <a
                              href={safeHref}
                              className="rsi600-today-link"
                              onClick={(e) => {
                                if (onNavigate) {
                                  e.preventDefault();
                                  onNavigate(safeHref);
                                }
                              }}
                            >
                              <span>继续推进</span>
                              <ShellIcon name="arrowRight" />
                            </a>
                          ) : null}
                        </div>
                      </article>
                    );
                  })}
                </div>
              )}
            </section>
          </div>
        </>
      )}
    </section>
  );
}

export default TodayCommandDeck;
