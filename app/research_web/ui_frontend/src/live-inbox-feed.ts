/**
 * Live Workspace Feed Aggregator for Notifications Drawer (`GlobalInboxDrawer`)
 * and Today Overview (`TodayWorkspace`).
 *
 * Aggregates existing read-only Research Web APIs (fail-safe per endpoint,
 * zero new backend endpoints, respects `withBase()` for multi-user gateways):
 *   1. `/api/research/report-workflows` — awaiting_review approvals, blocked_data, dispatched/needs_attention, completed history
 *   2. `/api/research/data/catalog` — configured & allowed sources currently failing/unavailable
 *   3. `/api/research/fingpt-harness/sessions?limit=12` — running/failed sessions + recent completed history
 *   4. `/api/research/datahub/onboarding/tasks?limit=20` — pending onboarding decisions/approvals & failures
 *   5. `/api/research/asset-notifications` — asset alert notifications
 */

import { withBase } from './AccountHistoryWorkspace';
import type { RawInboxEvent } from './GlobalInboxDrawer';
import type {
  TodayActionItem,
  TodayApprovalItem,
  TodayDataImpactItem,
} from './TodayWorkspace';

export interface ReportWorkflowRunLite {
  id?: string;
  workflow_id?: string;
  status?: string;
  period_label?: string;
  summary?: string;
  failure_code?: string | null;
  agent_name?: string;
  updated_at?: number | string | null;
  created_at?: number | string | null;
}

export interface ReportWorkflowLite {
  id: string;
  name: string;
  status?: string;
  next_run_at?: string | null;
  latest_run?: ReportWorkflowRunLite | null;
}

export interface CatalogSourceLite {
  id: string;
  name: string;
  readiness?: {
    configured?: boolean;
    allowed?: boolean;
    callable?: boolean;
    integration_state?: string | null;
    health?: string | null;
    failure_code?: string | null;
    last_checked_at?: string | null;
  } | null;
}

export interface FinGPTSessionLite {
  id: string;
  title?: string;
  status?: string;
  model?: string;
  deep_research?: boolean;
  turn_count?: number;
  updated_at?: number | string | null;
  created_at?: number | string | null;
}

export interface OnboardingTaskLite {
  id: string;
  source_name?: string;
  source_id?: string;
  title?: string;
  status?: string;
  summary?: string;
  updated_at?: string | number | null;
  created_at?: string | number | null;
}

export interface AssetNotificationLite {
  id?: string;
  symbol?: string;
  title?: string;
  summary?: string;
  message?: string;
  read?: boolean;
  created_at?: string | number | null;
  timestamp?: string | number | null;
  href?: string;
}

export interface LiveFeedSourcesInput {
  reportWorkflows?: ReportWorkflowLite[];
  catalogSources?: CatalogSourceLite[];
  fingptSessions?: FinGPTSessionLite[];
  onboardingTasks?: OnboardingTaskLite[];
  assetNotifications?: AssetNotificationLite[];
  nowMs?: number;
}

export interface LiveWorkspaceFeedSnapshot {
  events: RawInboxEvent[];
  actionItems: TodayActionItem[];
  dataImpacts: TodayDataImpactItem[];
  pendingApprovals: TodayApprovalItem[];
  fetchedAt: string;
  failedSources: string[];
}

export interface PersistedInboxState {
  readIds: string[];
  resolvedIds: string[];
}

const INBOX_PERSIST_KEY = 'rwb.inbox.state.v1';
const MAX_PERSISTED_IDS = 300;
const FAILED_SESSION_WINDOW_MS = 7 * 24 * 60 * 60 * 1000;
const FEED_CACHE_TTL_MS = 15_000;

export const LIVE_FEED_REFRESH_EVENT = 'rwb-live-feed-refresh';

export function isLiveHttpRuntime(): boolean {
  try {
    if (typeof window === 'undefined' || typeof fetch !== 'function') return false;
    const proto = String(window.location?.protocol || '');
    return proto === 'http:' || proto === 'https:';
  } catch {
    return false;
  }
}

function toIsoTimestamp(value: number | string | null | undefined, fallbackIso: string): string {
  if (typeof value === 'number' && Number.isFinite(value) && value > 0) {
    const ms = value > 1e12 ? value : value * 1000;
    const date = new Date(ms);
    if (!Number.isNaN(date.getTime())) return date.toISOString();
  }
  if (typeof value === 'string' && value.trim()) {
    const trimmed = value.trim();
    const numeric = Number(trimmed);
    if (Number.isFinite(numeric) && numeric > 0) {
      return toIsoTimestamp(numeric, fallbackIso);
    }
    const parsed = new Date(trimmed);
    if (!Number.isNaN(parsed.getTime())) return parsed.toISOString();
    return trimmed;
  }
  return fallbackIso;
}

function toEpochMs(value: number | string | null | undefined): number | null {
  if (typeof value === 'number' && Number.isFinite(value) && value > 0) {
    return value > 1e12 ? value : value * 1000;
  }
  if (typeof value === 'string' && value.trim()) {
    const parsed = Date.parse(value.trim());
    if (Number.isFinite(parsed)) return parsed;
  }
  return null;
}

function toLocalShortTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 16).replace('T', ' ');
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function truncateLabel(raw: string | undefined, maxLen = 44): string {
  const clean = String(raw || '').replace(/\s+/g, ' ').trim();
  if (!clean) return '未命名研究';
  return clean.length > maxLen ? `${clean.slice(0, maxLen - 1)}…` : clean;
}

function failureReasonLabel(code?: string | null): string {
  const c = String(code || '').trim();
  if (!c) return '探测异常';
  const map: Record<string, string> = {
    blocked_dependency: '缺少运行依赖',
    provider_timeout: '上游取数超时',
    blocked_config: '凭据或配置缺失',
    auth_failed: '凭据鉴权失败',
    rate_limited: '触发上游频控',
    network_error: '网络连接失败',
  };
  return map[c] || c;
}

export function readPersistedInboxState(): PersistedInboxState {
  try {
    if (typeof window === 'undefined' || !window.localStorage) {
      return { readIds: [], resolvedIds: [] };
    }
    const raw = window.localStorage.getItem(INBOX_PERSIST_KEY);
    if (!raw) return { readIds: [], resolvedIds: [] };
    const parsed = JSON.parse(raw) as Partial<PersistedInboxState>;
    return {
      readIds: Array.isArray(parsed.readIds) ? parsed.readIds.filter((v): v is string => typeof v === 'string') : [],
      resolvedIds: Array.isArray(parsed.resolvedIds)
        ? parsed.resolvedIds.filter((v): v is string => typeof v === 'string')
        : [],
    };
  } catch {
    return { readIds: [], resolvedIds: [] };
  }
}

export function savePersistedInboxState(next: PersistedInboxState): void {
  try {
    if (typeof window === 'undefined' || !window.localStorage) return;
    const payload: PersistedInboxState = {
      readIds: Array.from(new Set(next.readIds)).slice(-MAX_PERSISTED_IDS),
      resolvedIds: Array.from(new Set(next.resolvedIds)).slice(-MAX_PERSISTED_IDS),
    };
    window.localStorage.setItem(INBOX_PERSIST_KEY, JSON.stringify(payload));
  } catch {
    /* ignore storage quota failures */
  }
}

/**
 * Pure projection from live backend API responses into Notifications & Today Workspace models.
 */
export function buildLiveWorkspaceFeed(input: LiveFeedSourcesInput): LiveWorkspaceFeedSnapshot {
  const nowMs = typeof input.nowMs === 'number' && Number.isFinite(input.nowMs) ? input.nowMs : Date.now();
  const nowIso = new Date(nowMs).toISOString();

  const events: RawInboxEvent[] = [];
  const actionItems: TodayActionItem[] = [];
  const dataImpacts: TodayDataImpactItem[] = [];
  const pendingApprovals: TodayApprovalItem[] = [];

  // 1. Report workflows (approvals / blocked_data / running / needs_attention / recent completed)
  for (const wf of input.reportWorkflows || []) {
    if (!wf || !wf.id) continue;
    const run = wf.latest_run || null;
    const runStatus = String(run?.status || '').toLowerCase();
    const wfStatus = String(wf.status || '').toLowerCase();
    const ts = toIsoTimestamp(run?.updated_at ?? run?.created_at ?? wf.next_run_at, nowIso);
    const runHref = run?.id
      ? `#/reports/${encodeURIComponent(wf.id)}?run=${encodeURIComponent(run.id)}`
      : `#/reports/${encodeURIComponent(wf.id)}`;
    const period = run?.period_label ? `${run.period_label} · ` : '';

    if (runStatus === 'awaiting_review') {
      const summary = run?.summary
        ? `${period}${truncateLabel(run.summary, 80)}`
        : `${period}报告已生成，等待审阅签发`;
      events.push({
        id: `report-review:${wf.id}:${run?.id || 'latest'}`,
        kind: 'approval',
        title: `报告待审阅：${wf.name}`,
        summary,
        status: 'pending',
        timestamp: ts,
        targetHref: runHref,
        resourceId: wf.id,
        ownerLabel: run?.agent_name || undefined,
      });
      pendingApprovals.push({
        id: `report-review:${wf.id}:${run?.id || 'latest'}`,
        title: `${wf.name}（${run?.period_label || '待审阅'}）`,
        requester: run?.agent_name || '周期报告',
        href: runHref,
        submittedAt: toLocalShortTime(ts),
      });
      actionItems.push({
        id: `today-report-review:${wf.id}`,
        title: `审阅并签发：${wf.name}`,
        moduleLabel: '报告',
        summary,
        href: runHref,
        icon: 'document',
      });
      continue;
    }

    if (runStatus === 'blocked_data' || runStatus === 'failed') {
      const reason = failureReasonLabel(run?.failure_code);
      const summary = `${period}取数或生成受阻（${reason}），需排查上游数据源或重新运行`;
      events.push({
        id: `report-blocked:${wf.id}:${run?.id || 'latest'}`,
        kind: 'data_delay',
        title: `报告数据阻塞：${wf.name}`,
        summary,
        rootCauseKey: `report-blocked:${wf.id}`,
        status: 'pending',
        timestamp: ts,
        targetHref: runHref,
        resourceId: wf.id,
        impactedItems: [wf.name],
      });
      dataImpacts.push({
        id: `impact-report:${wf.id}`,
        sourceName: `${wf.name}（${reason}）`,
        rootCauseKey: `report-blocked:${wf.id}`,
        impactedReports: [wf.name],
        managementHref: runHref,
        documentId: wf.id,
      });
      actionItems.push({
        id: `today-report-blocked:${wf.id}`,
        title: `排查阻塞报告：${wf.name}`,
        moduleLabel: '报告',
        summary,
        href: runHref,
        icon: 'warning',
      });
      continue;
    }

    if (wfStatus === 'needs_attention') {
      const summary = '周期报告配置或运行状态待检查，请进入报告工作台核对。';
      events.push({
        id: `report-attention:${wf.id}`,
        kind: 'research_todo',
        title: `报告待关注：${wf.name}`,
        summary,
        status: 'pending',
        timestamp: ts,
        targetHref: `#/reports/${encodeURIComponent(wf.id)}`,
        resourceId: wf.id,
      });
      actionItems.push({
        id: `today-report-attention:${wf.id}`,
        title: `核对周期报告：${wf.name}`,
        moduleLabel: '报告',
        summary,
        href: `#/reports/${encodeURIComponent(wf.id)}`,
        icon: 'document',
      });
      continue;
    }

    if (runStatus === 'dispatched' || runStatus === 'running' || runStatus === 'queued') {
      const summary = `${period}已派发执行，等待产出交付物`;
      events.push({
        id: `report-running:${wf.id}:${run?.id || 'latest'}`,
        kind: 'research_todo',
        title: `报告生成中：${wf.name}`,
        summary,
        status: 'pending',
        timestamp: ts,
        targetHref: runHref,
        resourceId: wf.id,
      });
      actionItems.push({
        id: `today-report-running:${wf.id}`,
        title: `跟进生成中报告：${wf.name}`,
        moduleLabel: '报告',
        summary,
        href: runHref,
        icon: 'clock',
      });
      continue;
    }

    if (runStatus === 'completed') {
      events.push({
        id: `report-done:${wf.id}:${run?.id || 'latest'}`,
        kind: 'notice',
        title: `报告已完成：${wf.name}`,
        summary: `${period}已完成交付归档`,
        status: 'succeeded',
        read: true,
        timestamp: ts,
        targetHref: runHref,
        resourceId: wf.id,
      });
    }
  }

  // 2. Data catalog health — surface ONLY configured & allowed sources that actually failed/blocked
  for (const src of input.catalogSources || []) {
    if (!src || !src.id) continue;
    const r = src.readiness;
    if (!r || !r.allowed || !r.configured) continue;
    const health = String(r.health || '').toLowerCase();
    const state = String(r.integration_state || '').toLowerCase();
    const isBroken =
      health === 'unavailable' ||
      health === 'error' ||
      health === 'failed' ||
      state === 'blocked_dependency';
    if (!isBroken) continue;

    const reason = failureReasonLabel(r.failure_code || state || health);
    const ts = toIsoTimestamp(r.last_checked_at, nowIso);
    events.push({
      id: `source-health:${src.id}`,
      kind: 'data_delay',
      title: `数据源异常：${src.name}`,
      summary: `${reason}，可能影响依赖该来源的行情或研究取数。`,
      rootCauseKey: `source:${src.id}`,
      status: 'pending',
      timestamp: ts,
      targetHref: '#/settings/data',
      resourceId: src.id,
      impactedItems: [src.name],
    });
    dataImpacts.push({
      id: `impact-source:${src.id}`,
      sourceName: src.name,
      rootCauseKey: `source:${src.id}`,
      impactedReports: [reason],
      managementHref: '#/settings/data',
    });
  }

  // 3. FinGPT sessions (running / recent failed -> actionable; recent completed -> history)
  let failedCount = 0;
  let completedCount = 0;
  for (const session of input.fingptSessions || []) {
    if (!session || !session.id) continue;
    const status = String(session.status || '').toLowerCase();
    const title = truncateLabel(session.title, 42);
    const ts = toIsoTimestamp(session.updated_at ?? session.created_at, nowIso);
    const href = `#/fingpt?session=${encodeURIComponent(session.id)}&view=ask&harness=1`;

    if (status === 'running' || status === 'queued' || status === 'streaming') {
      const summary = `${session.deep_research ? '深度研究' : '研究任务'}正在运行 · ${session.model || 'FinGPT'}`;
      events.push({
        id: `fingpt-run:${session.id}`,
        kind: 'research_todo',
        title: `FinGPT 运行中：${title}`,
        summary,
        status: 'pending',
        timestamp: ts,
        targetHref: href,
        resourceId: session.id,
      });
      actionItems.push({
        id: `today-fingpt-run:${session.id}`,
        title: `进行中研究：${title}`,
        moduleLabel: 'FinGPT',
        summary,
        href,
        icon: 'chat',
      });
      continue;
    }

    if (status === 'failed' && failedCount < 3) {
      const updatedMs = toEpochMs(session.updated_at ?? session.created_at);
      if (updatedMs === null || nowMs - updatedMs <= FAILED_SESSION_WINDOW_MS) {
        failedCount += 1;
        const summary = `模型 ${session.model || '--'} 执行异常，点击查看详情或重试`;
        events.push({
          id: `fingpt-failed:${session.id}`,
          kind: 'retry_failure',
          title: `FinGPT 执行失败：${title}`,
          summary,
          rootCauseKey: `fingpt-failed:${session.id}`,
          status: 'pending',
          timestamp: ts,
          targetHref: href,
          resourceId: session.id,
        });
        actionItems.push({
          id: `today-fingpt-failed:${session.id}`,
          title: `重试失败研究：${title}`,
          moduleLabel: 'FinGPT',
          summary,
          href,
          icon: 'chat',
        });
      }
      continue;
    }

    if (status === 'completed' && completedCount < 5) {
      completedCount += 1;
      events.push({
        id: `fingpt-done:${session.id}`,
        kind: 'notice',
        title: `FinGPT 完成：${title}`,
        summary: `${session.deep_research ? '深度研究' : '快速研究'} · ${session.turn_count || 1} 轮 · ${session.model || 'FinGPT'}`,
        status: 'succeeded',
        read: true,
        timestamp: ts,
        targetHref: href,
        resourceId: session.id,
      });
    }
  }

  // 4. DataHub AI onboarding tasks (pending decisions / failures)
  for (const task of input.onboardingTasks || []) {
    if (!task || !task.id) continue;
    const status = String(task.status || '').toLowerCase();
    const label = task.source_name || task.title || task.source_id || task.id;
    const ts = toIsoTimestamp(task.updated_at ?? task.created_at, nowIso);
    if (['awaiting_decision', 'awaiting_approval', 'needs_decision', 'paused', 'pending_review'].includes(status)) {
      events.push({
        id: `onboarding-approval:${task.id}`,
        kind: 'approval',
        title: `新源接入待确认：${label}`,
        summary: task.summary || 'AI 自主接入任务需要您确认配置或放行。',
        status: 'pending',
        timestamp: ts,
        targetHref: '#/settings/data',
        resourceId: task.id,
      });
      pendingApprovals.push({
        id: `onboarding-approval:${task.id}`,
        title: `新源接入：${label}`,
        requester: 'DataHub AI 接入',
        href: '#/settings/data',
        submittedAt: toLocalShortTime(ts),
      });
    } else if (status === 'failed') {
      events.push({
        id: `onboarding-failed:${task.id}`,
        kind: 'data_delay',
        title: `新源接入失败：${label}`,
        summary: task.summary || '请前往数据源中心查看失败原因。',
        rootCauseKey: `onboarding:${task.id}`,
        status: 'pending',
        timestamp: ts,
        targetHref: '#/settings/data',
        resourceId: task.id,
      });
    }
  }

  // 5. Asset alert notifications
  for (const item of input.assetNotifications || []) {
    if (!item) continue;
    const id = item.id || `${item.symbol || 'asset'}:${item.timestamp || item.created_at || ''}`;
    const ts = toIsoTimestamp(item.timestamp ?? item.created_at, nowIso);
    events.push({
      id: `asset-notif:${id}`,
      kind: item.read ? 'notice' : 'research_todo',
      title: item.title || (item.symbol ? `标的提醒：${item.symbol}` : '标的提醒'),
      summary: item.summary || item.message || '',
      status: item.read ? 'resolved' : 'pending',
      read: Boolean(item.read),
      timestamp: ts,
      targetHref: item.href || (item.symbol ? `#/assets/${encodeURIComponent(item.symbol)}` : '#/assets/search'),
    });
  }

  return {
    events,
    actionItems,
    dataImpacts,
    pendingApprovals,
    fetchedAt: nowIso,
    failedSources: [],
  };
}

let cachedSnapshot: { data: LiveWorkspaceFeedSnapshot; expiresAt: number } | null = null;
let inflightRequest: Promise<LiveWorkspaceFeedSnapshot> | null = null;

async function fetchJsonSafe<T>(path: string, signal?: AbortSignal): Promise<{ ok: boolean; data: T | null }> {
  if (typeof fetch !== 'function') return { ok: false, data: null };
  try {
    const res = await fetch(withBase(path), {
      credentials: 'same-origin',
      cache: 'no-store',
      signal,
    });
    if (!res.ok) return { ok: false, data: null };
    const data = (await res.json()) as T;
    return { ok: true, data };
  } catch {
    return { ok: false, data: null };
  }
}

export function clearLiveWorkspaceFeedCache(): void {
  cachedSnapshot = null;
}

export async function fetchLiveWorkspaceFeed(options?: {
  force?: boolean;
  signal?: AbortSignal;
}): Promise<LiveWorkspaceFeedSnapshot> {
  const force = Boolean(options?.force);
  const now = Date.now();
  if (!force && cachedSnapshot && cachedSnapshot.expiresAt > now) {
    return cachedSnapshot.data;
  }
  if (!force && inflightRequest) {
    return inflightRequest;
  }

  const run = (async () => {
    const [reportsRes, catalogRes, sessionsRes, onboardingRes, assetNotifRes] = await Promise.all([
      fetchJsonSafe<{ items?: ReportWorkflowLite[] }>('/api/research/report-workflows', options?.signal),
      fetchJsonSafe<{ sources?: CatalogSourceLite[] }>('/api/research/data/catalog', options?.signal),
      fetchJsonSafe<{ items?: FinGPTSessionLite[] }>('/api/research/fingpt-harness/sessions?limit=12', options?.signal),
      fetchJsonSafe<{ items?: OnboardingTaskLite[] }>('/api/research/datahub/onboarding/tasks?limit=20', options?.signal),
      fetchJsonSafe<{ items?: AssetNotificationLite[] }>('/api/research/asset-notifications', options?.signal),
    ]);

    const failedSources: string[] = [];
    if (!reportsRes.ok) failedSources.push('报告工作流');
    if (!catalogRes.ok) failedSources.push('数据源目录');
    if (!sessionsRes.ok) failedSources.push('FinGPT 会话');
    if (!onboardingRes.ok) failedSources.push('新源接入队列');

    const snapshot = buildLiveWorkspaceFeed({
      reportWorkflows: Array.isArray(reportsRes.data?.items) ? reportsRes.data!.items : [],
      catalogSources: Array.isArray(catalogRes.data?.sources) ? catalogRes.data!.sources : [],
      fingptSessions: Array.isArray(sessionsRes.data?.items) ? sessionsRes.data!.items : [],
      onboardingTasks: Array.isArray(onboardingRes.data?.items) ? onboardingRes.data!.items : [],
      assetNotifications: Array.isArray(assetNotifRes.data?.items) ? assetNotifRes.data!.items : [],
    });
    snapshot.failedSources = failedSources;
    cachedSnapshot = { data: snapshot, expiresAt: Date.now() + FEED_CACHE_TTL_MS };
    return snapshot;
  })();

  inflightRequest = run;
  try {
    return await run;
  } finally {
    if (inflightRequest === run) inflightRequest = null;
  }
}
