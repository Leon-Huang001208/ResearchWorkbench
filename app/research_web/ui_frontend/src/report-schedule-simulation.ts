export type SimulationRow = {
  workflow_id: string;
  name?: string;
  eligible: boolean;
  reason?: string | null;
  saved_next_run_at?: string;
  legacy_next_run_at?: string;
  automation_next_run_at?: string | null;
};

const reasons = new Map([
  ['schedule_owner_required', '需保留原周报执行权限'],
  ['schedule_external_dispatch', '由外部系统派发'],
  ['schedule_time_mismatch', '下次触发时间不一致或已过期'],
  ['schedule_already_managed', '已有运行中的自动化计划'],
  ['schedule_migration_unsupported', '暂不支持此日程类型'],
]);

export function simulationLabel(row: SimulationRow) {
  if (row.eligible) return '时间一致';
  return reasons.get(row.reason ?? '') ?? '请检查原报告版本和日程';
}

export class SimulationError extends Error {}

function validInstant(value: unknown): value is string {
  return typeof value === 'string' && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?\+00:00$/.test(value)
    && Number.isFinite(Date.parse(value)) && new Date(value).toISOString().slice(0, 19) === value.slice(0, 19);
}

function validRow(row: SimulationRow) {
  if (!row || typeof row.workflow_id !== 'string' || !row.workflow_id.trim()
    || (row.name !== undefined && typeof row.name !== 'string')) return false;
  const times = [row.saved_next_run_at, row.legacy_next_run_at, row.automation_next_run_at];
  if (row.eligible === false) return typeof row.reason === 'string' && times.every(t => t == null || validInstant(t));
  return row.eligible === true && row.reason == null && times.every(t => validInstant(t) && t === times[0]);
}

export async function simulateReportSchedules(signal: AbortSignal): Promise<SimulationRow[]> {
  const headers = new Headers({ Accept: 'application/json', 'Content-Type': 'application/json' });
  const user = (globalThis as { __RWB_USER_ID__?: string }).__RWB_USER_ID__;
  if (user) headers.set('X-RWB-Page-User', user);
  const response = await fetch('/api/research/automations/migrations/report-schedules/preview', {
    method: 'POST', headers, body: '{}', credentials: 'same-origin', cache: 'no-store', signal,
  });
  if (response.status === 403) throw new SimulationError('当前账号无权模拟日程。');
  if (response.status === 404) throw new SimulationError('当前环境未启用日程模拟。');
  if (response.status !== 200) throw new SimulationError('模拟失败，请重试。');
  const items: SimulationRow[] = (await response.json())?.items;
  if (!Array.isArray(items) || !items.every(validRow) || new Set(items.map(row => row.workflow_id)).size !== items.length) {
    throw new SimulationError('模拟结果不完整，请核对服务版本。');
  }
  return items;
}
