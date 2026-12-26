import type {
  DraftHandoffPayload,
  HandoffDeclaredGap,
  HandoffEvidenceRefInput,
  HandoffSectionInput,
  HandoffSourceKind,
  FrozenPoolSnapshotInput,
} from '../report-editor-api';
import { HARNESS_SETTINGS_HREF } from '../report-editor-api';
import type {
  LocalReportEntry,
  ReportProjectSummary,
  ReportRunStepStateModel,
  WorkspaceNotice,
} from '../workspace-types';

export { HARNESS_SETTINGS_HREF };

export const WEEKDAYS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'] as const;
export const FORMAT_OPTIONS = ['html', 'md', 'pdf', 'docx', 'xlsx', 'pptx'] as const;
export const GROUP_OPTIONS = [
  { value: '', label: '未指定小组' },
  { value: 'macro', label: '宏观经济组' },
  { value: 'strategy', label: '策略研究组' },
  { value: 'tech', label: '大科技产业组' },
  { value: 'manufacturing', label: '制造与新能源组' },
  { value: 'consumer', label: '大消费产业组' },
  { value: 'healthcare', label: '医药保健组' },
  { value: 'energy', label: '能源与基建组' },
  { value: 'finance', label: '金融与地产组' },
  { value: 'quant', label: '量化与基金组' },
] as const;

export const CODEX_CRON_PROMPT = `调用 RWB MCP 的 list_report_workflows(due_only=true) 检查当前到期或待处理的固定报告。
若 due_count == 0，直接汇报“当前无到期固定报告”并结束；
否则对每条到期报告依次执行：
1. 调用 claim_report_run(workflow_id=..., agent_name="codex") 认领任务并读取完整生产规范（brief，含 workflow_steps 与 workbook_policies）；
2. 按 workflow_steps 顺序完成底稿刷新、DataHub 取数、Web Search / 知识库检索、图表表格更新与正文撰写，并用 update_report_run_status(run_id=..., status="running", step_updates=[...]) 同步各步进度；
3. 生成必需格式文件后调用 submit_report_run_artifact 回传交付物（大文件可用 append=true 分片或直传 HTTP upload 端点）；
4. 调用 update_report_run_status(run_id=..., status="awaiting_review", summary=..., data_status="passed", quality_status="passed") 提交人工审阅。`;

export const STEP_STATUS_LABELS: Record<ReportRunStepStateModel['status'], string> = {
  pending: '待执行',
  running: '执行中',
  completed: '已完成',
  skipped: '已跳过',
  failed: '失败',
};

export const STEP_CHANNEL_PRESETS = [
  'Wind Excel',
  'Web Search',
  '知识库检索',
  'DataHub MCP',
  '原生图表更新',
  '动态表格回填',
  '模板组装',
  'RWB MCP 回传',
] as const;

export function stepStatusDotTone(
  status: ReportRunStepStateModel['status'],
): 'success' | 'info' | 'danger' | 'neutral' {
  if (status === 'completed') return 'success';
  if (status === 'running') return 'info';
  if (status === 'failed') return 'danger';
  return 'neutral';
}

export function formatShortRunId(id: string): string {
  if (!id || id.length <= 16) return id;
  return `${id.slice(0, 8)}…${id.slice(-8)}`;
}

export function toTone(tone?: WorkspaceNotice['tone']): 'info' | 'success' | 'warning' | 'danger' {
  if (tone === 'error') return 'danger';
  if (tone === 'warning') return 'warning';
  if (tone === 'success') return 'success';
  return 'info';
}

export const workflowsHref = '#/reports?view=workflows';

export function reportHref(
  id: string,
  tab: 'production' | 'configuration' | 'history' = 'production',
  runId?: string,
): string {
  if (!id) return workflowsHref;
  const params = new URLSearchParams({ tab });
  if (runId) params.set('run', runId);
  return `#/reports/${encodeURIComponent(id)}?${params.toString()}`;
}

export function runStatusTone(status: string): 'neutral' | 'info' | 'success' | 'warning' | 'danger' {
  if (status === 'completed') return 'success';
  if (status === 'awaiting_review') return 'warning';
  if (status === 'dispatched' || status === 'running') return 'info';
  if (status === 'failed' || status === 'revision_requested' || status === 'blocked_data') {
    return 'danger';
  }
  return 'neutral';
}

export function gateTone(status?: string): 'neutral' | 'info' | 'success' | 'warning' | 'danger' {
  if (status === 'passed' || status === 'complete' || status === 'finalized') return 'success';
  if (status === 'awaiting_review' || status === 'incomplete') return 'warning';
  if (status === 'dispatched' || status === 'running') return 'info';
  if (
    status === 'failed' ||
    status === 'blocked_data' ||
    status === 'rejected' ||
    status === 'invalid' ||
    status === 'invalidated'
  ) {
    return 'danger';
  }
  return 'neutral';
}

export async function copyText(text: string, label: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    (globalThis as { __RWB_TOAST__?: { show?: (msg: string, opts?: Record<string, unknown>) => void } })
      .__RWB_TOAST__?.show?.(`已复制${label}`, { tone: 'success' });
    return true;
  } catch {
    (globalThis as { __RWB_TOAST__?: { show?: (msg: string, opts?: Record<string, unknown>) => void } })
      .__RWB_TOAST__?.show?.('剪贴板不可用，请手动复制', { tone: 'warning' });
    return false;
  }
}

export function slugifyId(raw: string): string {
  const ascii = raw
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 48);
  return ascii.length >= 2 ? ascii : '';
}

export function readReportsBasePath(): string {
  const fromGlobal = (globalThis as { __RWB_BASE_PATH__?: string }).__RWB_BASE_PATH__;
  if (typeof fromGlobal === 'string' && /^(\/[a-z0-9][a-z0-9_-]{0,31}){1,4}$/.test(fromGlobal)) {
    return fromGlobal;
  }
  const meta =
    typeof document !== 'undefined'
      ? document.querySelector('meta[name="rwb-base-path"]')?.getAttribute('content') || ''
      : '';
  return /^(\/[a-z0-9][a-z0-9_-]{0,31}){1,4}$/.test(meta) ? meta : '';
}

export function withReportsBase(path: string): string {
  const base = readReportsBasePath();
  if (!base || !path.startsWith('/') || path.startsWith('//')) return path;
  if (path === base || path.startsWith(`${base}/`)) return path;
  return `${base}${path}`;
}

export function formatSharedTemplateTime(ts?: number | null): string {
  if (typeof ts !== 'number' || !Number.isFinite(ts) || ts <= 0) return '';
  const diffSec = Math.max(0, Math.floor(Date.now() / 1000 - ts));
  if (diffSec < 60) return '刚刚';
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m 前`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h 前`;
  return `${Math.floor(diffSec / 86400)}d 前`;
}

export type LocalMountStatus = 'loading' | 'mounted' | 'unmounted' | 'offline' | 'error';

export interface LocalReportsErrorState {
  status: number;
  code: string;
  title: string;
  message: string;
}

export function formatLocalReportBytes(bytes?: number | null): string {
  if (typeof bytes !== 'number' || !Number.isFinite(bytes) || bytes < 0) return '—';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function resolveLocalExt(entry: LocalReportEntry): string {
  const raw = (entry.ext || '').trim().toLowerCase();
  if (raw) return raw.startsWith('.') ? raw : `.${raw}`;
  const idx = entry.name.lastIndexOf('.');
  return idx > 0 ? entry.name.slice(idx).toLowerCase() : '';
}

export function resolveLocalExtBadge(entry: LocalReportEntry): string {
  const ext = resolveLocalExt(entry);
  if (ext === '.md' || ext === '.markdown') return 'MD';
  if (ext === '.pdf') return 'PDF';
  if (ext === '.txt') return 'TXT';
  return ext ? ext.slice(1).toUpperCase() : 'FILE';
}

export function mapLocalReportsError(
  status: number,
  code: string,
  message?: string,
): LocalReportsErrorState {
  if (status === 409 || code === 'local_data_bridge_offline') {
    return {
      status: 409,
      code: 'local_data_bridge_offline',
      title: '本机桥接离线',
      message: message || '本机桥接尚未在线，请先在终端启动桥接后再刷新。',
    };
  }
  if (code === 'reports_dir_not_mounted') {
    return {
      status: 400,
      code: 'reports_dir_not_mounted',
      title: '未挂载本机研报目录',
      message: message || '请在启动桥接时传入 --reports-dir 参数指定只读研报目录。',
    };
  }
  if (code === 'unsupported_extension') {
    return {
      status: 400,
      code: 'unsupported_extension',
      title: '不支持的文件格式',
      message: message || '仅支持预览 .md、.markdown、.pdf 与 .txt 文件。',
    };
  }
  if (status === 403 || code === 'path_outside_mount') {
    return {
      status: 403,
      code: 'path_outside_mount',
      title: '访问被拒绝 (403)',
      message: message || '不允许访问挂载目录之外的路径或越界符号链接。',
    };
  }
  if (status === 404 || code === 'file_not_found') {
    return {
      status: 404,
      code: 'file_not_found',
      title: '文件或目录不存在 (404)',
      message: message || '目标路径不存在或已被移除，请刷新目录。',
    };
  }
  if (status === 413 || code === 'file_too_large') {
    return {
      status: 413,
      code: 'file_too_large',
      title: '文件超出预览限制 (413)',
      message: message || 'Markdown / 文本上限 2 MB，PDF 上限 15 MB。',
    };
  }
  return {
    status,
    code: code || 'unknown',
    title: '读取失败',
    message: message || '读取本机研报失败，请稍后重试。',
  };
}

export interface NormalizedReportError {
  key: string;
  message: string;
}

const RAW_CODE_ONLY_PATTERN = /^[a-z0-9_.:/\-\s()[\]]+$/i;

export function humanizeReportError(
  input: unknown,
  statusHint?: number,
): NormalizedReportError {
  let rawMessage = '';
  let rawCode = '';
  let status = typeof statusHint === 'number' && Number.isFinite(statusHint) ? statusHint : 0;

  if (typeof input === 'string') {
    rawMessage = input.trim();
  } else if (input && typeof input === 'object') {
    const rec = input as {
      message?: unknown;
      code?: unknown;
      status?: unknown;
      detail?: unknown;
      error?: { message?: unknown; code?: unknown } | string;
    };
    if (typeof rec.code === 'string') rawCode = rec.code.trim();
    if (typeof rec.status === 'number' && Number.isFinite(rec.status)) status = rec.status;
    if (typeof rec.message === 'string') rawMessage = rec.message.trim();
    else if (typeof rec.detail === 'string') rawMessage = rec.detail.trim();
    if (rec.error && typeof rec.error === 'object') {
      if (!rawCode && typeof rec.error.code === 'string') rawCode = rec.error.code.trim();
      if (!rawMessage && typeof rec.error.message === 'string') rawMessage = rec.error.message.trim();
    } else if (!rawMessage && typeof rec.error === 'string') {
      rawMessage = rec.error.trim();
    }
  }

  const combined = `${rawCode} ${rawMessage}`.trim();
  const lower = combined.toLowerCase();

  if (!combined && !status) {
    return { key: 'generic', message: '报告数据加载失败，请稍后点击重试。' };
  }

  if (
    lower.includes('account_store_failed') ||
    lower.includes('account_store_unavailable') ||
    lower.includes('database is locked') ||
    lower.includes('sqlite')
  ) {
    return {
      key: 'account_store_failed',
      message: '账号与报告存储暂时繁忙，请稍后点击重试。',
    };
  }

  if (
    lower.includes('report_workflows_unavailable') ||
    lower.includes('report_service_unavailable') ||
    lower.includes('workflows_unavailable')
  ) {
    return {
      key: 'report_workflows_unavailable',
      message: '报告服务暂时不可用，请确认本地服务已就绪后点击重试。',
    };
  }

  if (
    status === 503 ||
    /\b503\b/.test(lower) ||
    lower.includes('service_unavailable') ||
    lower.includes('service unavailable')
  ) {
    return {
      key: 'service_unavailable',
      message: '报告服务暂时繁忙或尚未就绪（503），请稍后点击重试。',
    };
  }

  if (
    status === 502 ||
    status === 504 ||
    /\b50[24]\b/.test(lower) ||
    lower.includes('bad_gateway') ||
    lower.includes('gateway_timeout') ||
    lower.includes('bad gateway') ||
    lower.includes('gateway timeout')
  ) {
    return {
      key: 'gateway_error',
      message: '本地服务连接超时或正在重启，请稍后点击重试。',
    };
  }

  if (
    status === 500 ||
    /\b500\b/.test(lower) ||
    lower.includes('internal_server_error') ||
    lower.includes('internal server error') ||
    lower.includes('internal_error')
  ) {
    return {
      key: 'internal_error',
      message: '报告服务处理请求时出现异常，请稍后点击重试。',
    };
  }

  if (
    status === 401 ||
    /\b401\b/.test(lower) ||
    lower.includes('unauthorized') ||
    lower.includes('not_authenticated') ||
    lower.includes('session_expired')
  ) {
    return {
      key: 'unauthorized',
      message: '登录状态已失效，请刷新页面重新登录后重试。',
    };
  }

  if (
    status === 403 ||
    /\b403\b/.test(lower) ||
    lower.includes('forbidden') ||
    lower.includes('permission_denied') ||
    lower.includes('access_denied')
  ) {
    return {
      key: 'forbidden',
      message: '当前账号暂无此报告的访问权限，请联系管理员确认授权。',
    };
  }

  if (status === 404 || lower.includes('not_found') || lower === 'not found') {
    return {
      key: 'not_found',
      message: '请求的报告或期次不存在，可能已被移动或删除。',
    };
  }

  if (status === 409 || lower.includes('version_conflict') || lower === 'conflict') {
    return {
      key: 'conflict',
      message: '稿件版本已发生变化，请刷新并重新核对后再操作。',
    };
  }

  if (
    lower.includes('failed to fetch') ||
    lower.includes('networkerror') ||
    lower.includes('network error') ||
    lower.includes('load failed') ||
    lower.includes('econnrefused') ||
    lower.includes('err_connection') ||
    lower.includes('err_network') ||
    lower.includes('timed out') ||
    lower.includes('timeout')
  ) {
    return {
      key: 'network_error',
      message: '网络连接异常或本地服务未响应，请检查服务运行状态后点击重试。',
    };
  }

  if (/[\u4e00-\u9fff]/.test(rawMessage)) {
    const cleaned = rawMessage
      .replace(/\b[a-z]+(?:_[a-z0-9]+){1,}\b/gi, '')
      .replace(/[（(]\s*[）)]/g, '')
      .replace(/\s{2,}/g, ' ')
      .trim();
    const message = cleaned || '报告数据加载失败，请稍后点击重试。';
    return { key: `zh:${message}`, message };
  }

  if (RAW_CODE_ONLY_PATTERN.test(combined) || !/[\u4e00-\u9fff]/.test(rawMessage)) {
    return {
      key: 'generic',
      message: '报告数据加载失败，请稍后点击重试。',
    };
  }

  return { key: `raw:${rawMessage}`, message: rawMessage };
}

export function mergeReportErrors(inputs: ReadonlyArray<unknown>): string | null {
  const seenKeys = new Set<string>();
  const seenMessages = new Set<string>();
  const messages: string[] = [];

  for (const item of inputs) {
    if (item === null || item === undefined) continue;
    if (typeof item === 'string' && !item.trim()) continue;
    const normalized = humanizeReportError(item);
    if (seenKeys.has(normalized.key) || seenMessages.has(normalized.message)) continue;
    seenKeys.add(normalized.key);
    seenMessages.add(normalized.message);
    messages.push(normalized.message);
  }

  if (!messages.length) return null;
  return messages.join(' ');
}

export function railQuietTag(
  item: ReportProjectSummary,
): { text: string; tone: 'warning' | 'info' | 'danger' | 'muted' } | null {
  const st = item.latestRun?.status;
  if (st === 'awaiting_review') return { text: '待审', tone: 'warning' };
  if (st === 'revision_requested') return { text: '待修', tone: 'danger' };
  if (st === 'dispatched') return { text: '已派发', tone: 'info' };
  if (st === 'running') return { text: '执行中', tone: 'info' };
  if (item.status === 'draft' || item.status === 'needs_attention') return { text: '草稿', tone: 'muted' };
  return null;
}

export const LOGIC_DRAFT_HANDOFF_KEY = 'rwb.reports.logic_draft_handoff.v1';

export interface LogicDraftHandoffPayload {
  draft_id?: string;
  source?: string;
  source_kind?: string;
  source_run_id?: string;
  source_version?: string;
  source_route?: string;
  title: string;
  target_kind?: string;
  target_id?: string;
  symbol?: string;
  markdown?: string;
  content?: string;
  summary?: string;
  sections?: Array<string | { id?: string; title?: string; heading?: string; content?: string; markdown?: string; body?: string }>;
  evidence_refs?: HandoffEvidenceRefInput[];
  declared_gaps?: HandoffDeclaredGap[];
  frozen_pool_snapshot?: FrozenPoolSnapshotInput | null;
  universe_version?: string;
  as_of_date?: string;
  generated_at?: string;
  created_at?: string;
}

export function parseDraftHandoffRaw(raw: string | null): LogicDraftHandoffPayload | null {
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as Record<string, unknown> | null;
    if (!parsed || typeof parsed !== 'object') return null;
    const source = parsed.source ? String(parsed.source) : undefined;
    const isStrategy = source === 'strategy_workbench';
    const isFinGPT = source === 'fingpt_harness';
    const title = String(parsed.title || '').trim();
    const markdown = String(parsed.markdown ?? parsed.content ?? '').trim();
    if (!title && !markdown) return null;
    return {
      draft_id: parsed.draft_id ? String(parsed.draft_id) : undefined,
      source,
      source_kind: parsed.source_kind ? String(parsed.source_kind) : undefined,
      source_run_id: parsed.source_run_id ? String(parsed.source_run_id) : undefined,
      source_version: parsed.source_version ? String(parsed.source_version) : undefined,
      source_route: parsed.source_route ? String(parsed.source_route) : undefined,
      title:
        title ||
        (isFinGPT
          ? '来自 FinGPT 的研究报告草稿'
          : isStrategy
            ? '来自策略工作台的配置周报草稿'
            : '来自 Logic OS 的研报草稿'),
      target_kind: parsed.target_kind ? String(parsed.target_kind) : undefined,
      target_id: parsed.target_id ? String(parsed.target_id) : undefined,
      symbol: parsed.symbol ? String(parsed.symbol) : undefined,
      markdown: markdown || title,
      summary: parsed.summary ? String(parsed.summary).trim() : undefined,
      sections: Array.isArray(parsed.sections)
        ? (parsed.sections as LogicDraftHandoffPayload['sections'])
        : undefined,
      evidence_refs: Array.isArray(parsed.evidence_refs)
        ? (parsed.evidence_refs as HandoffEvidenceRefInput[])
        : undefined,
      declared_gaps: Array.isArray(parsed.declared_gaps)
        ? (parsed.declared_gaps as HandoffDeclaredGap[])
        : undefined,
      frozen_pool_snapshot:
        parsed.frozen_pool_snapshot && typeof parsed.frozen_pool_snapshot === 'object'
          ? (parsed.frozen_pool_snapshot as FrozenPoolSnapshotInput)
          : undefined,
      universe_version: parsed.universe_version ? String(parsed.universe_version) : undefined,
      as_of_date: parsed.as_of_date ? String(parsed.as_of_date) : undefined,
      generated_at: parsed.generated_at ? String(parsed.generated_at) : undefined,
      created_at: parsed.created_at ? String(parsed.created_at) : undefined,
    };
  } catch {
    return null;
  }
}

export function readLogicDraftHandoff(): LogicDraftHandoffPayload | null {
  if (typeof window === 'undefined') return null;
  let localDraft: LogicDraftHandoffPayload | null = null;
  let sessionDraft: LogicDraftHandoffPayload | null = null;
  try {
    localDraft = parseDraftHandoffRaw(window.localStorage?.getItem(LOGIC_DRAFT_HANDOFF_KEY) ?? null);
  } catch {
    localDraft = null;
  }
  try {
    sessionDraft = parseDraftHandoffRaw(window.sessionStorage?.getItem(LOGIC_DRAFT_HANDOFF_KEY) ?? null);
  } catch {
    sessionDraft = null;
  }
  if (localDraft && sessionDraft) {
    const localTs = Date.parse(localDraft.generated_at || localDraft.created_at || '') || 0;
    const sessionTs = Date.parse(sessionDraft.generated_at || sessionDraft.created_at || '') || 0;
    return localTs >= sessionTs ? localDraft : sessionDraft;
  }
  return localDraft || sessionDraft;
}

export function clearLogicDraftHandoff(): void {
  if (typeof window === 'undefined') return;
  try {
    window.localStorage?.removeItem(LOGIC_DRAFT_HANDOFF_KEY);
  } catch {
    // Ignore storage errors.
  }
  try {
    window.sessionStorage?.removeItem(LOGIC_DRAFT_HANDOFF_KEY);
  } catch {
    // Ignore storage errors.
  }
}

export function summarizeLogicDraft(draft: LogicDraftHandoffPayload): string {
  if (draft.summary) return draft.summary;
  const parts: string[] = [];
  if (draft.as_of_date) parts.push(`截至 ${draft.as_of_date}`);
  if (draft.symbol) parts.push(`标的 ${draft.symbol}`);
  if (draft.sections?.length) parts.push(`含 ${draft.sections.length} 个结构化章节`);
  const firstBodyLine = (draft.markdown || '')
    .split(/\r?\n/)
    .map((line) => line.replace(/^#+\s*/, '').replace(/^[-*]\s*/, '').trim())
    .find((line) => line.length >= 6 && line !== draft.title);
  if (firstBodyLine) {
    parts.push(firstBodyLine.length > 90 ? `${firstBodyLine.slice(0, 90)}…` : firstBodyLine);
  }
  if (draft.source === 'fingpt_harness') {
    return parts.join(' · ') || '已从 FinGPT 带入研究报告草稿，可直接预览、复制或保存为正式报告草稿。';
  }
  if (draft.source === 'strategy_workbench') {
    return parts.join(' · ') || '已从策略工作台带入配置周报草稿，可直接预览、复制或保存为正式报告草稿。';
  }
  return parts.join(' · ') || '已从 Logic OS 带入结构化研报草稿，可直接预览、复制或保存为正式报告草稿。';
}

function mapHandoffSourceKind(draft: LogicDraftHandoffPayload): HandoffSourceKind {
  const raw = (draft.source_kind || '').trim();
  if (
    raw === 'strategy_run' ||
    raw === 'pit_cockpit' ||
    raw === 'logic_thesis' ||
    raw === 'experiment' ||
    raw === 'dossier' ||
    raw === 'observation' ||
    raw === 'framework'
  ) {
    return raw;
  }
  if (draft.source === 'strategy_workbench') return 'pit_cockpit';
  if (draft.target_kind === 'dossier' || draft.target_kind === 'entity') return 'dossier';
  if (draft.target_kind === 'framework') return 'framework';
  return 'logic_thesis';
}

export function logicDraftToHandoffPayload(
  draft: LogicDraftHandoffPayload,
  workflowId?: string | null,
): DraftHandoffPayload {
  const sourceKind = mapHandoffSourceKind(draft);
  const sourceRunId = (
    draft.source_run_id ||
    draft.target_id ||
    draft.draft_id ||
    draft.symbol ||
    'handoff-draft'
  ).slice(0, 160);
  const period = draft.as_of_date || new Date().toLocaleDateString('sv-SE');
  const sections: HandoffSectionInput[] = [];
  if (Array.isArray(draft.sections)) {
    draft.sections.forEach((sec, idx) => {
      if (typeof sec === 'string') {
        const heading = sec.trim();
        if (heading) sections.push({ id: `sec_${idx + 1}`, heading });
      } else if (sec && typeof sec === 'object') {
        const heading = String(sec.heading || sec.title || '').trim();
        const body = String(sec.markdown || sec.content || sec.body || '').trim();
        if (heading) {
          sections.push({
            id: sec.id || `sec_${idx + 1}`,
            heading,
            markdown: body,
          });
        }
      }
    });
  }
  const markdown = (draft.markdown || draft.content || '').trim();
  const summary = (draft.summary || summarizeLogicDraft(draft)).slice(0, 4000);
  return {
    source_kind: sourceKind,
    source_run_id: sourceRunId,
    source_version: draft.source_version || draft.generated_at || draft.created_at || '',
    source_title: draft.title.slice(0, 200),
    source_route: draft.source_route || '',
    workflow_id: workflowId || null,
    space_type: 'personal',
    title: draft.title.slice(0, 160),
    period,
    summary,
    markdown: markdown || summary,
    sections,
    universe_version: draft.universe_version || '',
    frozen_pool_snapshot: draft.frozen_pool_snapshot || null,
    evidence_refs: draft.evidence_refs || [],
    declared_gaps: draft.declared_gaps || [],
    data_as_of: draft.as_of_date || '',
  };
}
