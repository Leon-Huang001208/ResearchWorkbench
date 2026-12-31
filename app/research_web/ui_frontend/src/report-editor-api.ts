import type {
  EditorLayoutMode,
  EditorLayoutPrefs,
  OfficeHandle,
  Period,
  ResearchSourcesResponse,
  Revision,
} from './reports/api/core-types';
import type { SyncViewpointsToLogicResponse } from './reports/api/collaboration';
import type {
  ConfiguredDeliveryChannelsResponse,
  DeliveryPreviewRequest,
  DeliveryPreviewResponse,
} from './reports/api/delivery';
import type {
  AgentExecutionJob,
  AgentProbeResult,
  DocumentPreviewStatus,
  ExternalAgentKind,
  ExternalAgentProfile,
  ExternalAgentsResponse,
  SharedHarnessKind,
  SharedHarnessesResponse,
} from './reports/api/external-agents';
import type {
  ApplyCorrectionPayload,
  ApplyCorrectionResponse,
  CorrectionAnalyzeResponse,
  CorrectionEventInput,
  DeterministicRulesCheckResponse,
  DraftHandoffPayload,
  PeriodicRefreshStatusResponse,
  ReportHandoffDraftListResponse,
  ReportHandoffDraftResponse,
  ReportHandoffPreviewResponse,
  RunCitationInput,
  RunCitationsResponse,
  TriggerPeriodicRefreshRequest,
  TriggerPeriodicRefreshResponse,
} from './reports/api/handoff-citations';
import type {
  ApplyWebCompanionOperationsRequest,
  ApplyWebCompanionOperationsResponse,
  CompanionNumericCheck,
  OfficeBootstrapResponse,
  OfficeCompanionStepEvent,
  OfficeCompanionStreamCallbacks,
  OfficeCompanionStreamRequest,
  OfficeCompanionTurn,
  OfficeOperation,
  OfficeThreadResponse,
  OpenRunInOfficeResponse,
} from './reports/api/office-companion';
import type {
  InspectOoxmlChartsResponse,
  ModernExportCapabilities,
  ModernExportDownloadResult,
  ModernExportMetadataResponse,
  ModernExportRequest,
} from './reports/api/ooxml-export';
import type {
  PlaceholderSlotRule,
  PlaceholderSlotRulePayload,
  RerunPlaceholderSlotRequest,
  RerunPlaceholderSlotResponse,
  RunPlaceholdersResponse,
} from './reports/api/placeholders';
import type {
  AiEditTemplatePackageRequest,
  AiEditTemplatePackageResponse,
  CreateTemplatePackagePayload,
  RollbackTemplatePackageResponse,
  TemplatePackageDetailResponse,
  TemplatePackageDiffResponse,
  TemplatePackageFormat,
  TemplatePackageMeta,
  TemplatePackageSnapshot,
} from './reports/api/template-packages';

export type TemplateDimension = 'visual' | 'structure' | 'data' | 'analysis' | 'writing' | 'production';

export type * from './reports/api/core-types';
export type * from './reports/api/templates';
export type * from './reports/api/orchestration';
export type * from './reports/api/collaboration';
export type * from './reports/api/delivery';
export type * from './reports/api/external-agents';
export type * from './reports/api/office-companion';
export type * from './reports/api/handoff-citations';
export type * from './reports/api/placeholders';
export type * from './reports/api/ooxml-export';
export type * from './reports/api/template-packages';

// ============================================================================
// Core Client, Layout Preferences & Office Sync Helpers
// ============================================================================

const LAYOUT_STORAGE_PREFIX = 'rwb.reportEditor.layout.v1';
const enc = encodeURIComponent;

function getPageUserId(): string | undefined {
  return (globalThis as { __RWB_USER_ID__?: string }).__RWB_USER_ID__;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null;
}

function extractApiError(
  rawText: string,
  fallbackMessage: string,
  fallbackCode?: string,
): { message: string; code?: string } {
  if (!rawText.trim()) return { message: fallbackMessage, code: fallbackCode };
  try {
    const parsed: unknown = JSON.parse(rawText);
    if (!isRecord(parsed)) return { message: fallbackMessage, code: fallbackCode };
    const errObj = isRecord(parsed.error) ? parsed.error : null;
    const message =
      (typeof errObj?.message === 'string' && errObj.message) ||
      (typeof parsed.message === 'string' && parsed.message) ||
      (typeof parsed.detail === 'string' && parsed.detail) ||
      fallbackMessage;
    const code = typeof errObj?.code === 'string' ? errObj.code : fallbackCode;
    return { message, code };
  } catch {
    return { message: fallbackMessage, code: fallbackCode };
  }
}

export function hasOfficeChangesSince(revisions: Revision[], base: string): boolean {
  const index = revisions.map((v) => v.sha).lastIndexOf(base);
  return index < 0 || revisions.slice(index + 1).some((v) => v.origin === 'office');
}

export function editorScenarioKey(filename: string, status: string, finalStatus: string): string {
  if (status === 'awaiting_review' || finalStatus === 'finalized') return 'review';
  const lower = (filename || '').toLowerCase();
  if (lower.endsWith('.pptx')) return 'pptx:edit';
  if (lower.endsWith('.xlsx')) return 'xlsx:edit';
  return 'docx:edit';
}

export function editorScenarioLabel(scenario: string): string {
  if (scenario === 'review') return '审阅视图';
  if (scenario === 'pptx:edit') return 'PPT 编辑';
  if (scenario === 'xlsx:edit') return 'Excel 底稿';
  return 'Word 编辑';
}

export function defaultLayoutPrefs(scenario: string): EditorLayoutPrefs {
  if (scenario === 'xlsx:edit') {
    return { layout: 'three_pane', leftCollapsed: false, rightCollapsed: true };
  }
  return { layout: 'three_pane', leftCollapsed: false, rightCollapsed: false };
}

function layoutStorageKey(): string {
  return `${LAYOUT_STORAGE_PREFIX}.${getPageUserId() || 'local'}`;
}

export function readLayoutPrefs(scenario: string): EditorLayoutPrefs {
  const fallback = defaultLayoutPrefs(scenario);
  try {
    const raw = globalThis.localStorage?.getItem(layoutStorageKey());
    if (!raw) return fallback;
    const parsed = JSON.parse(raw) as Record<string, Partial<EditorLayoutPrefs>>;
    const entry = parsed?.[scenario];
    if (!entry || typeof entry !== 'object') return fallback;
    const layout: EditorLayoutMode =
      entry.layout === 'focus' || entry.layout === 'split_agent' || entry.layout === 'three_pane'
        ? entry.layout
        : fallback.layout;
    return {
      layout,
      leftCollapsed: typeof entry.leftCollapsed === 'boolean' ? entry.leftCollapsed : fallback.leftCollapsed,
      rightCollapsed: typeof entry.rightCollapsed === 'boolean' ? entry.rightCollapsed : fallback.rightCollapsed,
    };
  } catch {
    return fallback;
  }
}

export function writeLayoutPrefs(scenario: string, prefs: EditorLayoutPrefs): void {
  try {
    const key = layoutStorageKey();
    const raw = globalThis.localStorage?.getItem(key);
    const map = raw ? (JSON.parse(raw) as Record<string, EditorLayoutPrefs>) : {};
    map[scenario] = prefs;
    globalThis.localStorage?.setItem(key, JSON.stringify(map));
  } catch {
    // Ignore storage quota or private-mode restrictions.
  }
}

export async function reportRequest<T>(url: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  headers.set('Accept', 'application/json');
  const user = getPageUserId();
  if (user) headers.set('X-RWB-Page-User', user);
  const method = (options.method || 'GET').toUpperCase();
  if (options.body || ['POST', 'PUT', 'PATCH', 'DELETE'].includes(method)) {
    headers.set('X-Research-User-Action', '?1');
    if (options.body && !(options.body instanceof FormData)) {
      headers.set('Content-Type', 'application/json');
    }
  }
  const response = await fetch(url, { ...options, headers, credentials: 'same-origin', cache: 'no-store' });
  const rawText = await response.text();
  let result: Record<string, unknown> = {};
  if (rawText.trim()) {
    try {
      result = JSON.parse(rawText) as Record<string, unknown>;
    } catch {
      if (!response.ok) {
        throw new Error(`报告请求失败（HTTP ${response.status}），请确认服务端已就绪`);
      }
      throw new Error('服务端返回了非 JSON 响应，请刷新页面重试');
    }
  }
  if (!response.ok) {
    const fallback =
      response.status === 409
        ? '稿件版本已变化，请重新核对'
        : `报告请求失败，HTTP ${response.status}`;
    const { message, code } = extractApiError(rawText, fallback);
    throw Object.assign(new Error(message), { code, status: response.status });
  }
  return result as T;
}

function postJson<T>(url: string, payload?: unknown, options: RequestInit = {}): Promise<T> {
  return reportRequest<T>(url, {
    ...options,
    method: 'POST',
    body: payload === undefined ? undefined : JSON.stringify(payload),
  });
}

function putJson<T>(url: string, payload: unknown): Promise<T> {
  return reportRequest<T>(url, { method: 'PUT', body: JSON.stringify(payload) });
}

export function isRouteNotMountedError(err: unknown): boolean {
  if (!err || typeof err !== 'object') return false;
  const status = (err as { status?: unknown }).status;
  return status === 404 || status === 405 || status === 501;
}

export async function fileDigest(file: File): Promise<string> {
  const bytes = await crypto.subtle.digest('SHA-256', await file.arrayBuffer());
  return Array.from(new Uint8Array(bytes), (byte) => byte.toString(16).padStart(2, '0')).join('');
}

export const pickOfficeFile = (globalThis as {
  showSaveFilePicker?: (options: { suggestedName: string }) => Promise<OfficeHandle>;
}).showSaveFilePicker?.bind(globalThis);

export async function writeOfficeCopy(
  handle: OfficeHandle,
  url: string,
  expected: string,
  previous?: string,
): Promise<void> {
  const resp = await fetch(url, { credentials: 'same-origin', cache: 'no-store' });
  if (!resp.ok) throw new Error('读取当前版本失败');
  const data = await resp.blob();
  if ((await fileDigest(new File([data], 'draft'))) !== expected) throw new Error('原稿版本已变化');
  const writer = await handle.createWritable();
  try {
    await writer.write(data);
    if (previous && (await fileDigest(await handle.getFile())) !== previous) {
      throw new Error('本机副本刚刚更新，请重试以合并新修改');
    }
    await writer.close();
  } catch (error) {
    await writer.abort().catch(() => undefined);
    throw error;
  }
}

// ============================================================================
// External Agents, Shared Harnesses & Research Sources
// ============================================================================

export const HARNESS_SETTINGS_HREF = '#/settings';

function mapSharedHarnessStatus(status?: string): ExternalAgentProfile['status'] {
  if (status === 'ready') return 'ready';
  if (status === 'unconfigured' || status === 'needs_config') return 'needs_config';
  if (status === 'not_installed' || status === 'disabled' || status === 'missing_binary') {
    return 'missing_binary';
  }
  return 'unreachable';
}

function normalizeSharedHarnessKind(
  kind?: string,
  transport?: string,
): { kind: ExternalAgentKind; harnessKind: SharedHarnessKind } {
  if (kind === 'external_dsh') {
    const isRemote = transport === 'http' || transport === 'ws';
    return { kind: isRemote ? 'webhook' : 'local_cli', harnessKind: 'external_dsh' };
  }
  if (
    kind === 'local_cli' ||
    kind === 'desktop_app' ||
    kind === 'webhook' ||
    kind === 'openai_compatible' ||
    kind === 'mcp'
  ) {
    return { kind, harnessKind: kind };
  }
  return { kind: 'local_cli', harnessKind: 'local_cli' };
}

export function normalizeSharedHarnessesResponse(
  raw: SharedHarnessesResponse,
): ExternalAgentsResponse {
  const sourceItems = Array.isArray(raw.items) ? raw.items : [];
  const items: ExternalAgentProfile[] = [];
  for (const entry of sourceItems) {
    if (!entry || typeof entry !== 'object' || entry.kind === 'desktop_app') continue;
    const { kind, harnessKind } = normalizeSharedHarnessKind(
      entry.kind,
      entry.effective_transport || entry.transport,
    );
    const id = String(entry.id || '').trim();
    if (!id) continue;
    const status = mapSharedHarnessStatus(entry.status);
    const available = typeof entry.available === 'boolean' ? entry.available : status === 'ready';
    const model = String(entry.model || entry.default_model || '').trim();
    items.push({
      id,
      name: String(entry.name || id),
      kind,
      harness_kind: harnessKind,
      builtin: entry.builtin,
      description: entry.description,
      adapter_type: entry.adapter_type,
      tier: entry.tier,
      command: entry.command,
      args: Array.isArray(entry.args) ? entry.args : undefined,
      input_mode: entry.input_mode,
      app_path: entry.app_path,
      url_scheme: entry.url_scheme,
      mcp_config_path: entry.mcp_config_path,
      model,
      default_model: String(entry.default_model || model),
      available_models: Array.isArray(entry.available_models) ? entry.available_models : undefined,
      model_flag: entry.model_flag,
      working_dir: entry.working_dir,
      url: entry.url || entry.endpoint_url,
      base_url: entry.base_url || entry.endpoint_url,
      api_key_env: entry.api_key_env,
      auth_env: entry.auth_env,
      system_prompt: entry.system_prompt,
      headers: entry.headers,
      timeout_seconds: entry.timeout_seconds,
      enabled: entry.enabled,
      resolved_command: entry.resolved_command || entry.executable_path,
      has_secret: entry.has_secret,
      supports_streaming: entry.supports_streaming,
      source_registry: 'shared_harnesses',
      available,
      status,
      status_label: String(entry.status_label || (available ? '已就绪' : '待配置')),
    });
  }

  const validIds = new Set(items.map((item) => item.id));
  const preferredId = String(
    raw.preference?.harness_id || raw.effective_default_agent_id || raw.default_agent_id || '',
  ).trim();
  const defaultAgentId = preferredId && validIds.has(preferredId) ? preferredId : '';
  const workflowDefaultId =
    raw.workflow_default_agent_id && validIds.has(raw.workflow_default_agent_id)
      ? raw.workflow_default_agent_id
      : '';
  const firstReady = items.find((item) => item.available)?.id || items[0]?.id || '';
  return {
    items,
    default_agent_id: defaultAgentId,
    workflow_default_agent_id: workflowDefaultId,
    effective_default_agent_id: workflowDefaultId || defaultAgentId || firstReady,
    ready_count: items.filter((item) => item.available).length,
  };
}

export async function fetchExternalAgents(api: string, workflowId = ''): Promise<ExternalAgentsResponse> {
  try {
    const shared = await reportRequest<SharedHarnessesResponse>(`${api}/harnesses?scope=reports`);
    return normalizeSharedHarnessesResponse(shared);
  } catch (err) {
    if (!isRouteNotMountedError(err)) throw err;
    const qs = workflowId ? `?workflow_id=${enc(workflowId)}` : '';
    return reportRequest<ExternalAgentsResponse>(`${api}/report-agents${qs}`);
  }
}

export function fetchResearchSources(
  api: string,
  params?: { kind?: string; q?: string },
  signal?: AbortSignal,
): Promise<ResearchSourcesResponse> {
  const query = new URLSearchParams();
  if (params?.kind && params.kind !== 'all') query.set('kind', params.kind);
  if (params?.q && params.q.trim()) query.set('q', params.q.trim());
  const qs = query.toString();
  return reportRequest<ResearchSourcesResponse>(`${api}/report-runs/editor/sources${qs ? `?${qs}` : ''}`, { signal });
}

export function saveExternalAgent(api: string, payload: Record<string, unknown>) {
  return postJson<ExternalAgentsResponse & { agent: ExternalAgentProfile }>(`${api}/report-agents`, payload);
}

export function deleteExternalAgent(api: string, agentId: string) {
  return reportRequest<ExternalAgentsResponse>(`${api}/report-agents/${enc(agentId)}`, { method: 'DELETE' });
}

export function setDefaultExternalAgent(api: string, agentId: string, workflowId = '') {
  return postJson<ExternalAgentsResponse>(`${api}/report-agents/default`, {
    agent_id: agentId,
    workflow_id: workflowId,
  });
}

export function probeExternalAgent(api: string, agentId: string) {
  return postJson<AgentProbeResult>(`${api}/report-agents/${enc(agentId)}/probe`);
}

export function executeExternalAgentJob(
  api: string,
  runId: string,
  payload: {
    agent_id: string;
    filename: string;
    revision?: string;
    task_kind: 'rewrite_object' | 'section_review' | 'custom_prompt';
    object_id?: string;
    section_group?: string;
    instruction: string;
    preserve_numbers?: boolean;
    model_override?: string;
    wait_seconds?: number;
  },
) {
  return postJson<AgentExecutionJob>(`${api}/report-runs/${enc(runId)}/agent-execute`, payload);
}

export function fetchAgentJob(api: string, jobId: string) {
  return reportRequest<AgentExecutionJob>(`${api}/report-agent-jobs/${enc(jobId)}`);
}

export function listRunAgentJobs(api: string, runId: string) {
  return reportRequest<{ items: AgentExecutionJob[] }>(`${api}/report-runs/${enc(runId)}/agent-jobs`);
}

export function cancelAgentJob(api: string, jobId: string) {
  return postJson<AgentExecutionJob>(`${api}/report-agent-jobs/${enc(jobId)}/cancel`);
}

export function applyAgentJob(
  api: string,
  jobId: string,
  payload: { revision?: string; override_text?: string; preserve_numbers?: boolean },
) {
  return postJson<{ job: AgentExecutionJob; revision: string; run: Period }>(
    `${api}/report-agent-jobs/${enc(jobId)}/apply`,
    payload,
  );
}

export function fetchPreviewStatus(api: string, runId: string, filename: string) {
  return reportRequest<DocumentPreviewStatus>(
    `${api}/report-runs/${enc(runId)}/editor/${enc(filename)}/preview-status`,
  );
}

export function renderDocumentPreview(api: string, runId: string, filename: string, force = false) {
  const qs = force ? '?force=true' : '';
  return postJson<DocumentPreviewStatus>(
    `${api}/report-runs/${enc(runId)}/editor/${enc(filename)}/preview-render${qs}`,
  );
}

export function openRunInEditor(api: string, runId: string) {
  return postJson<Period>(`${api}/report-runs/${enc(runId)}/editor/open`);
}

// ============================================================================
// Handoffs, Citations, Corrections, Periodic Refresh & Delivery Preview
// ============================================================================

export function previewReportHandoff(
  api: string,
  payload: DraftHandoffPayload,
  signal?: AbortSignal,
): Promise<ReportHandoffPreviewResponse> {
  return postJson<ReportHandoffPreviewResponse>(`${api}/report-runs/handoffs/preview`, payload, { signal });
}

export function createReportHandoffDraft(
  api: string,
  payload: DraftHandoffPayload,
  options?: { idempotencyKey?: string; signal?: AbortSignal },
): Promise<ReportHandoffDraftResponse> {
  const key = (options?.idempotencyKey || payload.request_id || '').trim();
  const headers: Record<string, string> = { 'X-Research-User-Action': '?1' };
  if (key) headers['Idempotency-Key'] = key;
  const bodyPayload: DraftHandoffPayload = key ? { ...payload, request_id: payload.request_id || key } : payload;
  return postJson<ReportHandoffDraftResponse>(`${api}/report-runs/handoffs/drafts`, bodyPayload, {
    headers,
    signal: options?.signal,
  });
}

export function listReportHandoffDrafts(
  api: string,
  params?: { request_id?: string; source_kind?: string; source_run_id?: string; limit?: number },
  signal?: AbortSignal,
): Promise<ReportHandoffDraftListResponse> {
  const query = new URLSearchParams();
  if (params?.request_id) query.set('request_id', params.request_id);
  if (params?.source_kind) query.set('source_kind', params.source_kind);
  if (params?.source_run_id) query.set('source_run_id', params.source_run_id);
  if (typeof params?.limit === 'number' && Number.isFinite(params.limit)) {
    query.set('limit', String(params.limit));
  }
  const qs = query.toString();
  return reportRequest<ReportHandoffDraftListResponse>(`${api}/report-runs/handoffs/drafts${qs ? `?${qs}` : ''}`, {
    signal,
  });
}

export function getReportRunHandoff(
  api: string,
  runId: string,
  signal?: AbortSignal,
): Promise<ReportHandoffDraftResponse> {
  return reportRequest<ReportHandoffDraftResponse>(`${api}/report-runs/${enc(runId)}/handoff`, { signal });
}

export function fetchRunCitations(api: string, runId: string, signal?: AbortSignal): Promise<RunCitationsResponse> {
  return reportRequest<RunCitationsResponse>(`${api}/report-runs/${enc(runId)}/citations`, { signal });
}

export function saveRunCitations(
  api: string,
  runId: string,
  citations: RunCitationInput[],
  replaceAll = true,
): Promise<RunCitationsResponse> {
  return putJson<RunCitationsResponse>(`${api}/report-runs/${enc(runId)}/citations`, {
    citations,
    replace_all: replaceAll,
  });
}

export function analyzeGlobalCorrections(
  api: string,
  event: CorrectionEventInput,
): Promise<CorrectionAnalyzeResponse> {
  return postJson<CorrectionAnalyzeResponse>(`${api}/report-runs/corrections/analyze`, event);
}

export function analyzeRunCorrection(
  api: string,
  runId: string,
  event: CorrectionEventInput,
): Promise<CorrectionAnalyzeResponse> {
  return postJson<CorrectionAnalyzeResponse>(`${api}/report-runs/${enc(runId)}/corrections/analyze`, event);
}

export function applyRunCorrection(
  api: string,
  runId: string,
  payload: ApplyCorrectionPayload,
): Promise<ApplyCorrectionResponse> {
  return postJson<ApplyCorrectionResponse>(`${api}/report-runs/${enc(runId)}/corrections/apply`, payload);
}

export function fetchRefreshStatus(
  api: string,
  runId: string,
  signal?: AbortSignal,
): Promise<PeriodicRefreshStatusResponse> {
  return reportRequest<PeriodicRefreshStatusResponse>(`${api}/report-runs/${enc(runId)}/refresh-status`, { signal });
}

export function triggerPeriodicRefresh(
  api: string,
  runId: string,
  payload: TriggerPeriodicRefreshRequest,
): Promise<TriggerPeriodicRefreshResponse> {
  return postJson<TriggerPeriodicRefreshResponse>(`${api}/report-runs/${enc(runId)}/refresh-data`, payload);
}

export function runDeterministicRulesCheck(
  api: string,
  runId: string,
  options?: { filename?: string; workbook?: string },
): Promise<DeterministicRulesCheckResponse> {
  return postJson<DeterministicRulesCheckResponse>(`${api}/report-runs/${enc(runId)}/rules-check`, options || {});
}

export function fetchDeliveryChannels(
  api: string,
  signal?: AbortSignal,
): Promise<ConfiguredDeliveryChannelsResponse> {
  return reportRequest<ConfiguredDeliveryChannelsResponse>(`${api}/report-runs/delivery-channels`, { signal });
}

export function previewDeliveryExecution(
  api: string,
  runId: string,
  payload: DeliveryPreviewRequest,
): Promise<DeliveryPreviewResponse> {
  return postJson<DeliveryPreviewResponse>(`${api}/report-runs/${enc(runId)}/deliveries/preview`, {
    ...payload,
    dry_run: true,
  });
}

export function syncRunViewpointsToLogic(
  api: string,
  runId: string,
  options?: { theme_slug?: string },
): Promise<SyncViewpointsToLogicResponse> {
  return postJson<SyncViewpointsToLogicResponse>(
    `${api}/report-runs/${enc(runId)}/viewpoints/sync-logic`,
    options || {},
  );
}

// ============================================================================
// Office Native Add-in & Web Reader Companion APIs
// ============================================================================

export function fetchOfficeBootstrap(api: string, signal?: AbortSignal): Promise<OfficeBootstrapResponse> {
  return reportRequest<OfficeBootstrapResponse>(`${api}/office-addin/bootstrap`, { signal });
}

export function fetchOfficeThread(
  api: string,
  docKey: string,
  signal?: AbortSignal,
): Promise<OfficeThreadResponse> {
  return reportRequest<OfficeThreadResponse>(`${api}/office-addin/threads/${enc(docKey)}`, { signal });
}

export function clearOfficeThread(api: string, docKey: string): Promise<{ doc_key: string; cleared: boolean }> {
  return reportRequest<{ doc_key: string; cleared: boolean }>(`${api}/office-addin/threads/${enc(docKey)}`, {
    method: 'DELETE',
  });
}

function dispatchOfficeSseFrame(frame: string, callbacks: OfficeCompanionStreamCallbacks): void {
  const lines = frame.split(/\r?\n/);
  let eventName = 'message';
  const dataLines: string[] = [];
  for (const rawLine of lines) {
    if (!rawLine || rawLine.startsWith(':')) continue;
    if (rawLine.startsWith('event:')) {
      eventName = rawLine.slice(6).trim();
    } else if (rawLine.startsWith('data:')) {
      dataLines.push(rawLine.slice(5).trimStart());
    }
  }
  if (!dataLines.length) return;
  const rawData = dataLines.join('\n').trim();
  if (!rawData || rawData === '[DONE]') return;
  let parsed: unknown;
  try {
    parsed = JSON.parse(rawData);
  } catch {
    return;
  }
  if (!isRecord(parsed)) return;
  if (eventName === 'step') {
    callbacks.onStep?.(parsed as unknown as OfficeCompanionStepEvent);
  } else if (eventName === 'delta' && typeof parsed.turn_id === 'string' && typeof parsed.text === 'string') {
    callbacks.onDelta?.({ turn_id: parsed.turn_id, text: parsed.text });
  } else if (
    eventName === 'operations' &&
    typeof parsed.turn_id === 'string' &&
    Array.isArray(parsed.operations) &&
    isRecord(parsed.numeric_check)
  ) {
    callbacks.onOperations?.({
      turn_id: parsed.turn_id,
      operations: parsed.operations as OfficeOperation[],
      numeric_check: parsed.numeric_check as unknown as CompanionNumericCheck,
    });
  } else if (
    eventName === 'done' &&
    typeof parsed.turn_id === 'string' &&
    isRecord(parsed.turn) &&
    typeof parsed.thread_length === 'number'
  ) {
    callbacks.onDone?.({
      turn_id: parsed.turn_id,
      turn: parsed.turn as unknown as OfficeCompanionTurn,
      thread_length: parsed.thread_length,
    });
  } else if (eventName === 'error' && typeof parsed.code === 'string' && typeof parsed.message === 'string') {
    callbacks.onError?.({
      turn_id: typeof parsed.turn_id === 'string' ? parsed.turn_id : undefined,
      code: parsed.code,
      message: parsed.message,
    });
  }
}

export async function streamOfficeCompanion(
  api: string,
  payload: OfficeCompanionStreamRequest,
  callbacks: OfficeCompanionStreamCallbacks,
  signal?: AbortSignal,
): Promise<void> {
  const headers = new Headers({
    Accept: 'text/event-stream',
    'Content-Type': 'application/json',
    'X-Research-User-Action': '?1',
  });
  const user = getPageUserId();
  if (user) headers.set('X-RWB-Page-User', user);

  const response = await fetch(`${api}/office-addin/stream`, {
    method: 'POST',
    headers,
    body: JSON.stringify(payload),
    credentials: 'same-origin',
    cache: 'no-store',
    signal,
  });

  if (!response.ok) {
    const rawText = await response.text().catch(() => '');
    const { message, code = 'office_companion_stream_error' } = extractApiError(
      rawText,
      `AI 助手请求失败（HTTP ${response.status}）`,
      'office_companion_stream_error',
    );
    callbacks.onError?.({ code, message });
    throw Object.assign(new Error(message), { code, status: response.status });
  }

  if (!response.body) {
    const fullText = await response.text();
    for (const chunk of fullText.split(/\r?\n\r?\n/)) {
      if (chunk.trim()) dispatchOfficeSseFrame(chunk, callbacks);
    }
    return;
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder('utf-8');
  let buffer = '';
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const parts = buffer.split(/\r?\n\r?\n/);
      buffer = parts.pop() || '';
      for (const frame of parts) {
        if (frame.trim()) dispatchOfficeSseFrame(frame, callbacks);
      }
    }
    buffer += decoder.decode();
    if (buffer.trim()) dispatchOfficeSseFrame(buffer, callbacks);
  } finally {
    reader.releaseLock();
  }
}

export function applyWebCompanionOperations(
  api: string,
  runId: string,
  payload: ApplyWebCompanionOperationsRequest,
): Promise<ApplyWebCompanionOperationsResponse> {
  return postJson<ApplyWebCompanionOperationsResponse>(
    `${api}/report-runs/${enc(runId)}/companion/apply-operations`,
    payload,
  );
}

export function openRunInOffice(
  api: string,
  runId: string,
  filename?: string | null,
): Promise<OpenRunInOfficeResponse> {
  return postJson<OpenRunInOfficeResponse>(`${api}/report-runs/${enc(runId)}/open-in-office`, {
    filename: filename || null,
  });
}

export function getOfficeManifestUrl(api: string, origin?: string): string {
  const qs = origin ? `?origin=${enc(origin)}` : '';
  return `${api}/office-addin/manifest.xml${qs}`;
}

// ============================================================================
// Placeholder Rules, OOXML Charts/Writeback & Modern Markdown Export
// ============================================================================

export function sanitizePlaceholderRulePayload(
  slot: PlaceholderSlotRule | PlaceholderSlotRulePayload,
): PlaceholderSlotRulePayload {
  const numOr = (value: unknown, fallback: number): number =>
    Number.isFinite(Number(value)) ? Number(value) : fallback;
  const optNum = (value: unknown): number | null =>
    typeof value === 'number' && Number.isFinite(value) ? value : null;
  const strList = (value: unknown): string[] => (Array.isArray(value) ? value.map(String) : []);

  return {
    slot_id: slot.slot_id || '',
    label: slot.label || '',
    section: slot.section || '',
    filename: slot.filename || '',
    object_id: slot.object_id || '',
    placeholder_key: slot.placeholder_key || '',
    replace_mode: slot.replace_mode === 'token' ? 'token' : 'paragraph',
    prompt: slot.prompt || '',
    keywords: strList(slot.keywords),
    knowledge_scope: {
      mode:
        slot.knowledge_scope?.mode === 'selected' || slot.knowledge_scope?.mode === 'none'
          ? slot.knowledge_scope.mode
          : 'all',
      kb_ids: strList(slot.knowledge_scope?.kb_ids),
      doc_ids: strList(slot.knowledge_scope?.doc_ids),
      time_window_days: optNum(slot.knowledge_scope?.time_window_days),
    },
    rag_config: {
      enabled: Boolean(slot.rag_config?.enabled ?? true),
      top_k: numOr(slot.rag_config?.top_k, 8),
      chunk_size: numOr(slot.rag_config?.chunk_size, 800),
      hybrid_alpha: numOr(slot.rag_config?.hybrid_alpha, 0.5),
    },
    rerank: {
      enabled: Boolean(slot.rerank?.enabled ?? false),
      model: slot.rerank?.model || '',
      top_n: numOr(slot.rerank?.top_n, 5),
    },
    semantic_filter: {
      enabled: Boolean(slot.semantic_filter?.enabled ?? false),
      min_score: numOr(slot.semantic_filter?.min_score, 0.65),
      include_topics: strList(slot.semantic_filter?.include_topics),
      exclude_topics: strList(slot.semantic_filter?.exclude_topics),
    },
    data_bindings: Array.isArray(slot.data_bindings)
      ? slot.data_bindings.map((b) => ({
          kind: b.kind || 'datahub',
          source: b.source || '',
          workbook: b.workbook || '',
          sheet: b.sheet || '',
          coord: b.coord || '',
          metric_key: b.metric_key || '',
          label: b.label || '',
          as_of: b.as_of || '',
        }))
      : [],
    constraints: {
      min_chars: optNum(slot.constraints?.min_chars),
      max_chars: optNum(slot.constraints?.max_chars),
      preserve_numbers: Boolean(slot.constraints?.preserve_numbers ?? false),
      forbidden_terms: strList(slot.constraints?.forbidden_terms),
      tone: slot.constraints?.tone || '',
      require_citations: Boolean(slot.constraints?.require_citations ?? false),
    },
  };
}

export function fetchRunPlaceholders(
  api: string,
  runId: string,
  filename = '',
  signal?: AbortSignal,
): Promise<RunPlaceholdersResponse> {
  const qs = filename ? `?filename=${enc(filename)}` : '';
  return reportRequest<RunPlaceholdersResponse>(`${api}/report-runs/${enc(runId)}/placeholders${qs}`, { signal });
}

export function saveRunPlaceholderRule(
  api: string,
  runId: string,
  slotId: string,
  rule: PlaceholderSlotRule | PlaceholderSlotRulePayload,
): Promise<{ ok: boolean; run_id: string; filename: string; slot: PlaceholderSlotRule }> {
  return putJson(
    `${api}/report-runs/${enc(runId)}/placeholders/${enc(slotId)}`,
    sanitizePlaceholderRulePayload(rule),
  );
}

export function bulkSaveRunPlaceholders(
  api: string,
  runId: string,
  payload: {
    filename?: string;
    slots: Array<PlaceholderSlotRule | PlaceholderSlotRulePayload>;
    replace_all?: boolean;
  },
): Promise<RunPlaceholdersResponse> {
  return putJson<RunPlaceholdersResponse>(`${api}/report-runs/${enc(runId)}/placeholders`, {
    filename: payload.filename || '',
    slots: payload.slots.map(sanitizePlaceholderRulePayload),
    replace_all: Boolean(payload.replace_all),
  });
}

export function deleteRunPlaceholderRule(
  api: string,
  runId: string,
  slotId: string,
): Promise<{ deleted: boolean; run_id: string; slot_id: string }> {
  return reportRequest(`${api}/report-runs/${enc(runId)}/placeholders/${enc(slotId)}`, { method: 'DELETE' });
}

export function rerunRunPlaceholderSlot(
  api: string,
  runId: string,
  slotId: string,
  payload: RerunPlaceholderSlotRequest,
): Promise<RerunPlaceholderSlotResponse> {
  return postJson<RerunPlaceholderSlotResponse>(
    `${api}/report-runs/${enc(runId)}/placeholders/${enc(slotId)}/rerun`,
    payload,
  );
}

export function inspectRunOoxmlCharts(
  api: string,
  runId: string,
  filename: string,
  signal?: AbortSignal,
): Promise<InspectOoxmlChartsResponse> {
  return reportRequest<InspectOoxmlChartsResponse>(
    `${api}/report-runs/${enc(runId)}/ooxml/${enc(filename)}/charts`,
    { signal },
  );
}

export function updateRunOoxmlCharts(
  api: string,
  runId: string,
  filename: string,
  payload: Record<string, unknown>,
): Promise<Record<string, unknown>> {
  return postJson<Record<string, unknown>>(
    `${api}/report-runs/${enc(runId)}/ooxml/${enc(filename)}/charts/update`,
    payload,
  );
}

export function writebackRunOoxmlWorkbook(
  api: string,
  runId: string,
  filename: string,
  payload: Record<string, unknown>,
): Promise<Record<string, unknown>> {
  return postJson<Record<string, unknown>>(
    `${api}/report-runs/${enc(runId)}/ooxml/${enc(filename)}/workbook/writeback`,
    payload,
  );
}

export function fetchModernExportCapabilities(
  api: string,
  signal?: AbortSignal,
): Promise<ModernExportCapabilities> {
  return reportRequest<ModernExportCapabilities>(`${api}/report-runs/export/capabilities`, { signal });
}

export function exportRunModernMetadata(
  api: string,
  runId: string,
  payload: Omit<ModernExportRequest, 'download'>,
): Promise<ModernExportMetadataResponse> {
  return postJson<ModernExportMetadataResponse>(`${api}/report-runs/${enc(runId)}/export/modern`, {
    ...payload,
    download: false,
  });
}

export async function downloadRunModernExport(
  api: string,
  runId: string,
  payload: Omit<ModernExportRequest, 'download'>,
): Promise<ModernExportDownloadResult> {
  const headers = new Headers({
    'Content-Type': 'application/json',
    'X-Research-User-Action': '?1',
  });
  const user = getPageUserId();
  if (user) headers.set('X-RWB-Page-User', user);

  const response = await fetch(`${api}/report-runs/${enc(runId)}/export/modern`, {
    method: 'POST',
    headers,
    body: JSON.stringify({ ...payload, download: true }),
    credentials: 'same-origin',
    cache: 'no-store',
  });
  if (!response.ok) {
    const rawText = await response.text().catch(() => '');
    const { message } = extractApiError(rawText, `现代导出失败（HTTP ${response.status}）`);
    throw Object.assign(new Error(message), { status: response.status });
  }
  const blob = await response.blob();
  const disposition = response.headers.get('Content-Disposition') || '';
  const utf8Match = disposition.match(/filename\*=UTF-8''([^;]+)/i);
  const plainMatch = disposition.match(/filename="([^"]+)"/i);
  const filename = utf8Match
    ? decodeURIComponent(utf8Match[1])
    : plainMatch
      ? plainMatch[1]
      : `report.${payload.format}`;
  const engineUsed = response.headers.get('X-RWB-Export-Engine') || 'unknown';
  const sha256 = response.headers.get('X-RWB-Export-Sha256') || '';
  return { blob, filename, engineUsed, sha256 };
}

// ============================================================================
// Versioned Template Packages (Word / PPT / Excel)
// ============================================================================

export function fetchTemplatePackages(
  api: string,
  options: { workflow_id?: string; format?: 'all' | TemplatePackageFormat } = {},
  signal?: AbortSignal,
): Promise<{ items: TemplatePackageMeta[]; total: number }> {
  const params = new URLSearchParams();
  if (options.workflow_id) params.set('workflow_id', options.workflow_id);
  if (options.format && options.format !== 'all') params.set('format', options.format);
  const qs = params.toString() ? `?${params.toString()}` : '';
  return reportRequest<{ items: TemplatePackageMeta[]; total: number }>(`${api}/report-template-packages${qs}`, {
    signal,
  });
}

export function createTemplatePackage(
  api: string,
  payload: CreateTemplatePackagePayload,
): Promise<{
  package: TemplatePackageMeta;
  snapshot: TemplatePackageSnapshot;
  placeholders: Record<string, unknown>;
  extraction_rules: Record<string, unknown>;
}> {
  return postJson(`${api}/report-template-packages`, payload);
}

export function uploadTemplatePackage(
  api: string,
  payload: { file: File; name: string; workflow_id?: string; description?: string },
): Promise<{
  package: TemplatePackageMeta;
  snapshot: TemplatePackageSnapshot;
  placeholders: Record<string, unknown>;
  extraction_rules: Record<string, unknown>;
}> {
  const form = new FormData();
  form.set('file', payload.file);
  form.set('name', payload.name);
  if (payload.workflow_id) form.set('workflow_id', payload.workflow_id);
  if (payload.description) form.set('description', payload.description);
  return reportRequest(`${api}/report-template-packages/upload`, { method: 'POST', body: form });
}

export function fetchTemplatePackageDetail(
  api: string,
  packageId: string,
  signal?: AbortSignal,
): Promise<TemplatePackageDetailResponse> {
  return reportRequest<TemplatePackageDetailResponse>(`${api}/report-template-packages/${enc(packageId)}`, { signal });
}

export function fetchTemplatePackageVersions(
  api: string,
  packageId: string,
  signal?: AbortSignal,
): Promise<{ package_id: string; current_version: number; items: TemplatePackageSnapshot[] }> {
  return reportRequest(`${api}/report-template-packages/${enc(packageId)}/versions`, { signal });
}

export function fetchTemplatePackageVersionDiff(
  api: string,
  packageId: string,
  version: number,
  againstVersion?: number | null,
  signal?: AbortSignal,
): Promise<TemplatePackageDiffResponse> {
  const qs = againstVersion != null ? `?against_version=${enc(String(againstVersion))}` : '';
  return reportRequest<TemplatePackageDiffResponse>(
    `${api}/report-template-packages/${enc(packageId)}/versions/${version}/diff${qs}`,
    { signal },
  );
}

export function getTemplatePackageDownloadUrl(api: string, packageId: string, version: number): string {
  return `${api}/report-template-packages/${enc(packageId)}/versions/${version}/download`;
}

export function aiEditTemplatePackage(
  api: string,
  packageId: string,
  payload: AiEditTemplatePackageRequest,
): Promise<AiEditTemplatePackageResponse> {
  return postJson<AiEditTemplatePackageResponse>(`${api}/report-template-packages/${enc(packageId)}/ai-edit`, payload);
}

export function rollbackTemplatePackage(
  api: string,
  packageId: string,
  payload: { target_version: number; reason?: string },
): Promise<RollbackTemplatePackageResponse> {
  return postJson<RollbackTemplatePackageResponse>(
    `${api}/report-template-packages/${enc(packageId)}/rollback`,
    payload,
  );
}
