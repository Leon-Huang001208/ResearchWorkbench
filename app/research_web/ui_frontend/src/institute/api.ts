import type {
  AgentMessagesResponse,
  CreateAgentPayload,
  CreateCasePayload,
  CreateGoalPayload,
  CreateProjectPayload,
  CreateTaskPayload,
  InstituteAgent,
  InstituteArtifact,
  InstituteCase,
  InstituteDecision,
  InstituteGoal,
  InstituteProject,
  InstituteRoutine,
  InstituteRun,
  InstituteSection,
  InstituteSkill,
  InstituteSmokeStatus,
  InstituteTask,
  InstituteTaskComment,
  InstituteTaskDetailPayload,
  InstituteWorkspacePayload,
  MessageToTaskPayload,
  PaperclipStatusPayload,
  PostTaskCommentPayload,
  ResolveDecisionPayload,
  RunTaskPayload,
  SaveSkillPayload,
  SendMessagePayload,
  SendMessageResponse,
  UpdateAgentPayload,
  UpdateGoalPayload,
  UpdateProjectPayload,
  UpdateTaskPayload,
} from './types';

export const INSTITUTE_API_BASE = '/api/research/institute';
export const PAPERCLIP_API_BASE = '/api/research/paperclip';
export const INSTITUTE_USER_ACTION_HEADER = 'X-Research-User-Action';

export const VALID_INSTITUTE_SECTIONS: ReadonlySet<InstituteSection> = new Set([
  'dashboard',
  'decisions',
  'status',
  'chat',
  'tasks',
  'projects',
  'routines',
  'artifacts',
  'cases',
  'goals',
  'agents',
  'org',
  'skills',
  'connectors',
  'audit',
]);

export function normalizeInstituteSection(raw?: string | null): InstituteSection {
  const norm = String(raw || '')
    .trim()
    .toLowerCase() as InstituteSection;
  return VALID_INSTITUTE_SECTIONS.has(norm) ? norm : 'dashboard';
}

export async function instituteFetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const method = String(init?.method || 'GET').toUpperCase();
  const headers = new Headers(init?.headers || {});
  if (!headers.has('Accept')) headers.set('Accept', 'application/json');
  if (method !== 'GET' && method !== 'HEAD') {
    if (!headers.has('Content-Type') && init?.body !== undefined) {
      headers.set('Content-Type', 'application/json');
    }
    if (!headers.has(INSTITUTE_USER_ACTION_HEADER)) {
      headers.set(INSTITUTE_USER_ACTION_HEADER, '?1');
    }
  }

  const resp = await fetch(path, {
    credentials: 'same-origin',
    ...init,
    headers,
  });

  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const errBody = (await resp.json()) as Record<string, unknown>;
      const msg = errBody?.detail ?? errBody?.error ?? errBody?.message;
      if (typeof msg === 'string' && msg.trim()) detail = msg.trim();
    } catch {
      // Non-JSON error body
    }
    throw new Error(detail);
  }

  return (await resp.json()) as T;
}

export async function fetchPaperclipStatus(
  signal?: AbortSignal,
): Promise<PaperclipStatusPayload> {
  return instituteFetchJson<PaperclipStatusPayload>(`${PAPERCLIP_API_BASE}/status`, {
    method: 'GET',
    signal,
  });
}

export async function ensurePaperclipRunning(): Promise<PaperclipStatusPayload> {
  return instituteFetchJson<PaperclipStatusPayload>(`${PAPERCLIP_API_BASE}/ensure-running`, {
    method: 'POST',
  });
}

export async function fetchInstituteWorkspace(
  signal?: AbortSignal,
): Promise<InstituteWorkspacePayload> {
  return instituteFetchJson<InstituteWorkspacePayload>(`${INSTITUTE_API_BASE}/workspace`, {
    method: 'GET',
    signal,
  });
}

export async function createInstituteAgent(
  payload: CreateAgentPayload,
): Promise<{ ok: boolean; agent: InstituteAgent }> {
  return instituteFetchJson<{ ok: boolean; agent: InstituteAgent }>(
    `${INSTITUTE_API_BASE}/agents`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
  );
}

export async function updateInstituteAgent(
  agentId: string,
  payload: UpdateAgentPayload,
): Promise<{ ok: boolean; agent: InstituteAgent }> {
  return instituteFetchJson<{ ok: boolean; agent: InstituteAgent }>(
    `${INSTITUTE_API_BASE}/agents/${encodeURIComponent(agentId)}`,
    {
      method: 'PATCH',
      body: JSON.stringify(payload),
    },
  );
}

export async function fetchAgentRuns(
  agentId: string,
  signal?: AbortSignal,
): Promise<{ ok: boolean; agent_id: string; runs: InstituteRun[] }> {
  return instituteFetchJson<{ ok: boolean; agent_id: string; runs: InstituteRun[] }>(
    `${INSTITUTE_API_BASE}/agents/${encodeURIComponent(agentId)}/runs`,
    {
      method: 'GET',
      signal,
    },
  );
}

export async function fetchAgentMessages(
  agentId: string,
  signal?: AbortSignal,
): Promise<AgentMessagesResponse> {
  return instituteFetchJson<AgentMessagesResponse>(
    `${INSTITUTE_API_BASE}/agents/${encodeURIComponent(agentId)}/messages`,
    {
      method: 'GET',
      signal,
    },
  );
}

export async function sendAgentMessage(
  agentId: string,
  payload: SendMessagePayload,
): Promise<SendMessageResponse> {
  return instituteFetchJson<SendMessageResponse>(
    `${INSTITUTE_API_BASE}/agents/${encodeURIComponent(agentId)}/messages`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
  );
}

export async function clearAgentMessages(agentId: string): Promise<AgentMessagesResponse> {
  return instituteFetchJson<AgentMessagesResponse>(
    `${INSTITUTE_API_BASE}/agents/${encodeURIComponent(agentId)}/messages`,
    {
      method: 'DELETE',
    },
  );
}

export async function submitMessageFeedback(
  messageId: string,
  feedback: 'up' | 'down' | 'clear',
): Promise<{ ok: boolean; message_id: string; feedback: string }> {
  return instituteFetchJson<{ ok: boolean; message_id: string; feedback: string }>(
    `${INSTITUTE_API_BASE}/messages/${encodeURIComponent(messageId)}/feedback`,
    {
      method: 'POST',
      body: JSON.stringify({ feedback }),
    },
  );
}

export async function convertMessageToTask(
  messageId: string,
  payload?: MessageToTaskPayload,
): Promise<{ ok: boolean; task: InstituteTask }> {
  return instituteFetchJson<{ ok: boolean; task: InstituteTask }>(
    `${INSTITUTE_API_BASE}/messages/${encodeURIComponent(messageId)}/to-task`,
    {
      method: 'POST',
      body: JSON.stringify(payload || {}),
    },
  );
}

export async function createInstituteTask(
  payload: CreateTaskPayload,
): Promise<{ ok: boolean; task: InstituteTask }> {
  return instituteFetchJson<{ ok: boolean; task: InstituteTask }>(
    `${INSTITUTE_API_BASE}/tasks`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
  );
}

export async function updateInstituteTask(
  taskId: string,
  payload: UpdateTaskPayload,
): Promise<{ ok: boolean; task: InstituteTask }> {
  return instituteFetchJson<{ ok: boolean; task: InstituteTask }>(
    `${INSTITUTE_API_BASE}/tasks/${encodeURIComponent(taskId)}`,
    {
      method: 'PATCH',
      body: JSON.stringify(payload),
    },
  );
}

export async function fetchTaskDetail(
  taskId: string,
  signal?: AbortSignal,
): Promise<InstituteTaskDetailPayload> {
  return instituteFetchJson<InstituteTaskDetailPayload>(
    `${INSTITUTE_API_BASE}/tasks/${encodeURIComponent(taskId)}`,
    {
      method: 'GET',
      signal,
    },
  );
}

export async function postTaskComment(
  taskId: string,
  payload: PostTaskCommentPayload,
): Promise<{
  ok: boolean;
  comment: InstituteTaskComment;
  run?: InstituteRun | null;
  agent_comment?: InstituteTaskComment | null;
  task: InstituteTask;
}> {
  return instituteFetchJson<{
    ok: boolean;
    comment: InstituteTaskComment;
    run?: InstituteRun | null;
    agent_comment?: InstituteTaskComment | null;
    task: InstituteTask;
  }>(`${INSTITUTE_API_BASE}/tasks/${encodeURIComponent(taskId)}/comments`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function runTaskAgent(
  taskId: string,
  payload?: RunTaskPayload,
): Promise<{
  ok: boolean;
  task: InstituteTask;
  run: InstituteRun;
  comment: InstituteTaskComment;
  artifact?: InstituteArtifact | null;
}> {
  return instituteFetchJson<{
    ok: boolean;
    task: InstituteTask;
    run: InstituteRun;
    comment: InstituteTaskComment;
    artifact?: InstituteArtifact | null;
  }>(`${INSTITUTE_API_BASE}/tasks/${encodeURIComponent(taskId)}/run`, {
    method: 'POST',
    body: JSON.stringify(payload || {}),
  });
}

export async function saveInstituteSkill(
  payload: SaveSkillPayload,
): Promise<{ ok: boolean; skill: InstituteSkill }> {
  return instituteFetchJson<{ ok: boolean; skill: InstituteSkill }>(
    `${INSTITUTE_API_BASE}/skills`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
  );
}

export async function resolveInstituteDecision(
  decisionId: string,
  payload: ResolveDecisionPayload,
): Promise<{ ok: boolean; decision: InstituteDecision }> {
  return instituteFetchJson<{ ok: boolean; decision: InstituteDecision }>(
    `${INSTITUTE_API_BASE}/decisions/${encodeURIComponent(decisionId)}/resolve`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
  );
}

export async function toggleInstituteRoutine(
  routineId: string,
  enabled: boolean,
): Promise<{ ok: boolean; routine: InstituteRoutine }> {
  return instituteFetchJson<{ ok: boolean; routine: InstituteRoutine }>(
    `${INSTITUTE_API_BASE}/routines/${encodeURIComponent(routineId)}`,
    {
      method: 'PATCH',
      body: JSON.stringify({ enabled }),
    },
  );
}

export async function createInstituteProject(
  payload: CreateProjectPayload,
): Promise<{ ok: boolean; project: InstituteProject }> {
  return instituteFetchJson<{ ok: boolean; project: InstituteProject }>(
    `${INSTITUTE_API_BASE}/projects`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
  );
}

export async function updateInstituteProject(
  projectId: string,
  payload: UpdateProjectPayload,
): Promise<{ ok: boolean; project: InstituteProject }> {
  return instituteFetchJson<{ ok: boolean; project: InstituteProject }>(
    `${INSTITUTE_API_BASE}/projects/${encodeURIComponent(projectId)}`,
    {
      method: 'PATCH',
      body: JSON.stringify(payload),
    },
  );
}

export async function createInstituteGoal(
  payload: CreateGoalPayload,
): Promise<{ ok: boolean; goal: InstituteGoal }> {
  return instituteFetchJson<{ ok: boolean; goal: InstituteGoal }>(
    `${INSTITUTE_API_BASE}/goals`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
  );
}

export async function updateInstituteGoal(
  goalId: string,
  payload: UpdateGoalPayload,
): Promise<{ ok: boolean; goal: InstituteGoal }> {
  return instituteFetchJson<{ ok: boolean; goal: InstituteGoal }>(
    `${INSTITUTE_API_BASE}/goals/${encodeURIComponent(goalId)}`,
    {
      method: 'PATCH',
      body: JSON.stringify(payload),
    },
  );
}

export async function createInstituteCase(
  payload: CreateCasePayload,
): Promise<{ ok: boolean; case: InstituteCase }> {
  return instituteFetchJson<{ ok: boolean; case: InstituteCase }>(
    `${INSTITUTE_API_BASE}/cases`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
  );
}

export async function runInstituteSmoke(): Promise<{
  ok: boolean;
  smoke_status: InstituteSmokeStatus;
}> {
  return instituteFetchJson<{ ok: boolean; smoke_status: InstituteSmokeStatus }>(
    `${INSTITUTE_API_BASE}/smoke`,
    {
      method: 'POST',
      body: JSON.stringify({}),
    },
  );
}

export function agentAvatarInitials(name?: string | null): string {
  const clean = String(name || '').trim();
  if (!clean) return '研';
  const asciiWords = clean.match(/[A-Za-z0-9]+/g);
  if (asciiWords && /^[\x20-\x7e]+$/.test(clean)) {
    return asciiWords
      .slice(0, 2)
      .map((part) => part[0]?.toUpperCase() || '')
      .join('');
  }
  return clean.slice(0, 2);
}

export function resolveAvatarToneClass(tone?: string | null, fallbackIndex = 0): string {
  const norm = String(tone || '')
    .trim()
    .toLowerCase();
  if (norm === 'accent' || norm === 'ic' || norm === 'chief') return 'is-tone-accent';
  if (norm === 'blue' || norm === 'ocean' || norm === 'macro' || norm === 's2') return 'is-tone-s2';
  if (norm === 'amber' || norm === 'gold' || norm === 'ember' || norm === 's3') return 'is-tone-s3';
  if (norm === 'green' || norm === 'grove' || norm === 'emerald' || norm === 's4') return 'is-tone-s4';
  if (norm === 'purple' || norm === 'iris' || norm === 'violet' || norm === 's5') return 'is-tone-s5';
  if (norm === 'rose' || norm === 'red' || norm === 'redteam' || norm === 's6') return 'is-tone-s6';
  const cycle = ['is-tone-accent', 'is-tone-s2', 'is-tone-s3', 'is-tone-s4', 'is-tone-s5', 'is-tone-s6'];
  return cycle[Math.abs(fallbackIndex) % cycle.length];
}

export interface StatusDisplayMeta {
  label: string;
  icon: string;
  tone: 'neutral' | 'info' | 'success' | 'warning' | 'danger';
}

export function taskStatusMeta(status?: string | null): StatusDisplayMeta {
  const norm = String(status || '')
    .trim()
    .toLowerCase();
  if (norm === 'done' || norm === 'completed' || norm === 'succeeded' || norm === 'pass' || norm === 'passed') {
    return { label: '已完成', icon: 'checkCircle', tone: 'success' };
  }
  if (norm === 'in_progress' || norm === 'running' || norm === 'active') {
    return { label: '进行中', icon: 'activity', tone: 'info' };
  }
  if (norm === 'blocked' || norm === 'warning' || norm === 'waiting' || norm === 'degraded') {
    return { label: norm === 'degraded' ? '降级' : '阻塞', icon: 'warning', tone: 'warning' };
  }
  if (norm === 'cancelled' || norm === 'failed' || norm === 'error' || norm === 'rejected') {
    return { label: norm === 'cancelled' ? '已取消' : '异常', icon: 'errorCircle', tone: 'danger' };
  }
  return { label: '待办', icon: 'clock', tone: 'neutral' };
}

export function agentStatusMeta(status?: string | null): StatusDisplayMeta {
  const norm = String(status || '')
    .trim()
    .toLowerCase();
  if (norm === 'active' || norm === 'running') {
    return { label: '运行中', icon: 'activity', tone: 'success' };
  }
  if (norm === 'paused') {
    return { label: '已暂停', icon: 'pause', tone: 'warning' };
  }
  if (norm === 'error' || norm === 'failed') {
    return { label: '异常', icon: 'errorCircle', tone: 'danger' };
  }
  return { label: '待命', icon: 'clock', tone: 'neutral' };
}

export function smokeStatusMeta(status?: string | null): StatusDisplayMeta {
  const norm = String(status || '')
    .trim()
    .toLowerCase();
  if (norm === 'passed' || norm === 'pass' || norm === 'ok') {
    return { label: '全部通过', icon: 'checkCircle', tone: 'success' };
  }
  if (norm === 'degraded' || norm === 'warning') {
    return { label: '部分降级', icon: 'warning', tone: 'warning' };
  }
  if (norm === 'failed' || norm === 'error') {
    return { label: '检查失败', icon: 'errorCircle', tone: 'danger' };
  }
  return { label: '未运行', icon: 'flask', tone: 'neutral' };
}

export function formatEngineModeLabel(mode?: string | null, modelLabel?: string | null): string {
  const norm = String(mode || '')
    .trim()
    .toLowerCase();
  if (norm === 'llm' || norm === 'openai_compatible' || norm === 'remote_llm') {
    return modelLabel && modelLabel.trim() ? `LLM · ${modelLabel.trim()}` : 'LLM';
  }
  if (norm === 'local_deterministic' || norm === 'deterministic' || norm === 'local') {
    return '本机 PIT';
  }
  if (modelLabel && modelLabel.trim()) return modelLabel.trim();
  return '';
}

export function formatDurationMs(ms?: number | null): string {
  if (typeof ms !== 'number' || !Number.isFinite(ms) || ms < 0) return '--';
  if (ms < 1000) return `${Math.round(ms)}ms`;
  return `${(ms / 1000).toFixed(1)}s`;
}

export function formatRelativeTime(iso?: string | null): string {
  const raw = String(iso || '').trim();
  if (!raw) return '--';
  const parsed = Date.parse(raw);
  if (!Number.isFinite(parsed)) {
    return raw.slice(0, 16);
  }
  const diffSec = Math.floor((Date.now() - parsed) / 1000);
  if (diffSec < 0) return '刚刚';
  if (diffSec < 60) return '刚刚';
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin} 分钟前`;
  const diffHour = Math.floor(diffMin / 60);
  if (diffHour < 24) return `${diffHour} 小时前`;
  const diffDay = Math.floor(diffHour / 24);
  if (diffDay < 30) return `${diffDay} 天前`;
  return formatShortDate(raw);
}

export function formatShortDate(iso?: string | null): string {
  const raw = String(iso || '').trim();
  if (!raw) return '--';
  const match = raw.match(/(\d{4})-(\d{2})-(\d{2})/);
  if (match) return `${match[2]}-${match[3]}`;
  return raw.slice(0, 10);
}

export function formatClockTime(iso?: string | null): string {
  const raw = String(iso || '').trim();
  if (!raw) return '--';
  const match = raw.match(/(\d{2}:\d{2})/);
  if (match) return match[1];
  return raw.slice(11, 16) || '--';
}

export function formatCnyAmount(amount?: number | null): string {
  if (typeof amount !== 'number' || !Number.isFinite(amount)) return '¥--';
  return `¥${amount.toFixed(2)}`;
}
