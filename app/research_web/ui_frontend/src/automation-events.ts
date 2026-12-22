export const pageSize = 5;
export const subscribers = { archive: '入库', analysis: '分析', notify: '提醒' } as const;
export type Subscriber = keyof typeof subscribers;
export type EventRow = {
  id: string;
  source: string;
  kind: 'announcement' | 'data_update' | 'research_update';
  object_id: string;
  revision: string;
  created_at: number;
  blocked: 'rule_cycle' | 'depth_limit' | null;
  rules: string[];
  subscriptions: Partial<Record<Subscriber, {
    status: 'pending' | 'running' | 'failed' | 'succeeded';
    attempt: number;
  }>>;
};
export type EventPage = { items: EventRow[]; total: number };
const endpoint = '/api/research/automations/events';

export class EventRequestError extends Error {}

function pageHeaders(): Record<string, string> {
  const user = (globalThis as { __RWB_USER_ID__?: string }).__RWB_USER_ID__;
  return user ? { 'X-RWB-Page-User': user } : {};
}

function validRow(row: EventRow): boolean {
  return !!row && typeof row.id === 'string' && /^[a-f0-9]{64}$/.test(row.id)
    && [row.object_id, row.source, row.revision].every(value => typeof value === 'string')
    && ['announcement', 'data_update', 'research_update'].includes(row.kind)
    && Number.isFinite(row.created_at) && Array.isArray(row.rules)
    && row.rules.every(rule => typeof rule === 'string')
    && [null, 'rule_cycle', 'depth_limit'].includes(row.blocked)
    && !!row.subscriptions && typeof row.subscriptions === 'object' && !Array.isArray(row.subscriptions)
    && Object.entries(row.subscriptions).every(([name, item]) => Object.hasOwn(subscribers, name)
      && item && ['pending', 'running', 'failed', 'succeeded'].includes(item.status)
      && Number.isSafeInteger(item.attempt) && item.attempt >= 0);
}

export async function loadEvents(offset: number, signal: AbortSignal): Promise<EventPage> {
  const response = await fetch(`${endpoint}?offset=${offset}&limit=${pageSize}`, { signal, cache: 'no-store', headers: pageHeaders() });
  if (response.status === 401) throw new EventRequestError('登录已失效或账号已变更，请刷新页面。');
  if (response.status === 403) throw new EventRequestError('当前账号无权查看自动化事件。');
  if (response.status === 404) throw new EventRequestError('当前环境未启用自动化事件。');
  if (!response.ok) throw new EventRequestError('事件读取失败，请刷新。');
  const page = await response.json();
  if (!Array.isArray(page?.items) || !page.items.every(validRow) || !Number.isSafeInteger(page.total) || page.total < page.items.length) throw new EventRequestError('事件列表格式异常。');
  return page;
}

export async function retryEvent(row: EventRow, name: Subscriber): Promise<EventRow> {
  const item = row.subscriptions[name];
  if (row.blocked || item?.status !== 'failed') throw new EventRequestError('仅失败的订阅可重试。');
  const response = await fetch(`${endpoint}/${encodeURIComponent(row.id)}/${name}/retry`, {
    method: 'POST',
    headers: { ...pageHeaders(), 'Content-Type': 'application/json', 'X-Research-User-Action': '?1' },
    body: JSON.stringify({ attempt: item.attempt }),
  });
  if (response.status === 401) throw new EventRequestError('登录已失效或账号已变更，请刷新页面。');
  if (response.status === 409) throw new EventRequestError('订阅状态已变化，请刷新后核对。');
  if (response.status !== 202) throw new EventRequestError('重试未获确认，请刷新后核对。');
  const next = await response.json();
  if (!validRow(next) || next.id !== row.id || next.subscriptions[name]?.status !== 'pending' || next.subscriptions[name].attempt !== item.attempt) {
    throw new EventRequestError('重试结果不明确，请刷新后核对。');
  }
  return next;
}
