// The shell and the skills bridge share this authenticated, same-origin client.
// @ts-expect-error The existing browser client is plain JavaScript.
import { createAPI, safeLog } from '../../ui/core.mjs';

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
export const api: {
  capabilities(): Promise<{ items: Row[] }>;
  capabilityVersion(id: string, version: number): Promise<Source>;
  sessions(): Promise<{ items: HistoryRow[] }>;
  create(body: { mode: string; title: string }): Promise<HistoryRow>;
  message(id: string, body: { text: string; capability_id: string; capability_version: number }, key: string): Promise<{ accepted: boolean }>;
  detail(id: string): Promise<Conversation>;
  cancel(id: string): Promise<unknown>;
} = createAPI();

export function failure(error: unknown) {
  safeLog('investor_session_failed');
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

export function question(target: string, frame: string, draft: string) {
  return [
    '研究对象及资料：' + target.trim(), '研究框架：' + frame, '问题：' + draft.trim(),
    '仅按本会话绑定的投资方法做第三人称模拟分析。分别列出看多与看空依据、最强反证、后续验证指标与改变判断的条件。',
    '区分当前推演、历史案例转述和可核实的原话。引用须注明材料、日期与位置，未读取或缺少的资料请明示，勿代本人发言。',
  ].join('\n');
}
