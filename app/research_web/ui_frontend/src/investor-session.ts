export type Investor = { id: string; name: string; version: number; category: string; description: string };
type Row = Investor & {
  builtin: boolean;
  enabled: boolean; status: string; kind: string; institute_group: string;
  readiness?: { admitted?: boolean };
};
type Binding = Pick<Investor, 'id' | 'version'>;
export type HistoryRow = { id: string; title: string; updated_at: string; mode: string };
export type Conversation = HistoryRow & {
  capability: Binding; capability_history: Binding[]; status: string; can_cancel: boolean;
  messages: { role: string; text: string }[];
};
type Source = Binding & { instructions: string; files: { path: string; content?: string }[] };
type InvestorAPI = {
  capabilities(): Promise<{ items: Row[] }>;
  capabilityVersion(id: string, version: number): Promise<Source>;
  sessions(): Promise<{ items: HistoryRow[] }>;
  create(body: { mode: string; title: string }): Promise<HistoryRow>;
  message(id: string, body: { text: string; capability_id: string; capability_version: number }, key: string): Promise<{ accepted: boolean }>;
  detail(id: string): Promise<Conversation>;
  cancel(id: string): Promise<unknown>;
};

// setup_web builds ui_frontend in isolation. Load the same browser module as
// app.mjs at runtime, preserving the server's mount prefix and auth handling.
let client: InvestorAPI | undefined;
let safeLog: ((event: string) => void) | undefined;
async function getClient(): Promise<InvestorAPI> {
  if (client) return client;
  const base = (globalThis as { __RWB_BASE_PATH__?: string }).__RWB_BASE_PATH__ || '';
  const url = new URL(base + '/static/core.mjs', window.location.origin);
  if (url.origin !== window.location.origin) throw new Error('站内会话地址无效');
  const core = await import(/* @vite-ignore */ url.href);
  safeLog = core.safeLog;
  return client ??= core.createAPI();
}

export const api: InvestorAPI = {
  capabilities: async () => (await getClient()).capabilities(),
  capabilityVersion: async (id, version) => (await getClient()).capabilityVersion(id, version),
  sessions: async () => (await getClient()).sessions(),
  create: async body => (await getClient()).create(body),
  message: async (id, body, key) => (await getClient()).message(id, body, key),
  detail: async id => (await getClient()).detail(id),
  cancel: async id => (await getClient()).cancel(id),
};

export function failure(error: unknown) {
  safeLog?.('investor_session_failed');
  return error instanceof Error ? error.message : '请求失败，请核对会话状态';
}

export async function roster() {
  return (await api.capabilities()).items.filter(row =>
    row.builtin === true && row.kind === 'skill' && row.institute_group === 'investors' && row.enabled === true &&
    row.status === 'enabled' && row.readiness?.admitted === true &&
    Number.isSafeInteger(row.version) && row.version > 0);
}

export function matches(a: Binding, b: Binding) {
  return a?.id === b.id && a?.version === b.version;
}

export async function authorize(person: Investor) {
  if (!(await roster()).some(row => matches(row, person))) {
    throw new Error('技能权限或发布版本已变化，请重新选择。');
  }
}

export function sessionTitle(person: Investor) {
  return ('面对面 · ' + person.name).slice(0, 80);
}

export async function readSession(id: string, person: Investor) {
  const row = await api.detail(id);
  if (row.id !== id || row.mode !== 'claw' || row.title !== sessionTitle(person) ||
    !matches(row.capability, person) || !row.capability_history?.length ||
    !row.capability_history.every(binding => matches(binding, person)) ||
    row.messages.filter(m => m.role === 'user').length > row.capability_history.length) {
    throw new Error('无法核对该侧历史的技能与版本，请到站内历史查看。');
  }
  return row;
}

export async function sendQuestion(id: string, person: Investor, text: string, key: string) {
  const response = await api.message(id, {
    text, capability_id: person.id, capability_version: person.version,
  }, key);
  if (!response.accepted) throw new Error('受理状态未知，请核对历史');
}

export type Task = { text: string; token: string; draft: string; selected: string };
export type SideState = {
  id?: string; row?: Conversation; draft: string; error: string;
  pending?: Task; accepted?: boolean; canCancel?: boolean;
};

// A detail read identifies the session, never the admission of a particular request.
export async function updateSide(previous: SideState, person: Investor, reserved: Set<string>,
  action: 'send' | 'cancel' | 'read', request?: Task): Promise<SideState> {
  const next = { ...previous, error: '' };
  try {
    if (action === 'send') {
      if (previous.accepted) throw new Error('已受理，请刷新');
      const turn = previous.pending || request;
      if (!turn) throw new Error('缺少提问');
      next.draft = turn.draft;
      await authorize(person);
      if (!next.id) {
        const created = await api.create({ mode: 'claw', title: sessionTitle(person) });
        if (!created.id || created.mode !== 'claw' || reserved.has(created.id)) {
          throw new Error('未能建立独立会话');
        }
        reserved.add(created.id);
        next.id = created.id;
      } else if (previous.row) {
        const current = await readSession(next.id, person);
        if (current.status === 'running' || current.can_cancel) throw new Error('请先刷新当前会话');
      }
      await authorize(person);
      try {
        await sendQuestion(next.id, person, turn.text, turn.token);
      } catch (error) {
        const status = (error as { status?: number })?.status;
        if (!status || ![400, 403, 422].includes(status)) next.pending = turn;
        throw error;
      }
      next.pending = undefined;
      next.draft = '';
      next.accepted = true;
    }
    if (!next.id) throw new Error('缺少会话');
    if (action === 'cancel') {
      const current = await readSession(next.id, person);
      if (current.can_cancel) await api.cancel(next.id);
    }
    const row = await readSession(next.id, person);
    // Preserve a verified stop action even if the permission changed during the read.
    next.canCancel = row.can_cancel;
    await authorize(person);
    next.row = row;
    next.accepted = false;
  } catch (error) {
    next.error = failure(error);
  }
  return next;
}

export function question(target: string, frame: string, draft: string) {
  return [
    '研究对象及资料：' + target.trim(), '研究框架：' + frame, '问题：' + draft.trim(),
    '仅按本会话绑定的投资方法做第三人称模拟分析。分别列出看多与看空依据、最强反证、后续验证指标与改变判断的条件。',
    '区分当前推演、历史案例转述和可核实的原话。引用须注明材料、日期与位置，未读取或缺少的资料请明示，勿代本人发言。',
  ].join('\n');
}
