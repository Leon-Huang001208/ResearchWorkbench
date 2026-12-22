type Row = Record<string, unknown>;
export const isRow = (x: unknown): x is Row => !!x && typeof x === 'object' && !Array.isArray(x);
export const unknown = '未确认';
export function label(map: Record<string, string>, value: unknown) {
  return typeof value === 'string' && Object.hasOwn(map, value) ? map[value] : unknown;
}
export const impactStates = {
  failed: '失败', blocked_version: '版本受阻', interrupted: '中断', blocked: '已阻断',
  incomplete: '不完整', invalid: '无效', disconnected: '连接中断', action_required: '待处理',
};
export const impactReasons = {
  service_stopped: '服务停止', service_restarted: '服务重启', blocked_version: '锁定版本不可用',
  report_failed: '报告运行失败', discovery_not_accepted: '跟踪结果未通过验收',
  discovery_previous_run_unconfirmed: '上次跟踪运行尚未确认', discovery_daily_model_limit: '已达每日模型调用上限',
  discovery_execution_unknown: '跟踪执行结果未知', discovery_execution_not_accepted: '跟踪执行未获接受',
  session_failed: '会话失败', session_interrupted: '会话中断', session_blocked: '会话受阻',
  session_incomplete: '会话不完整', session_invalid: '会话无效', session_disconnected: '会话连接中断',
  session_blocked_version: '会话版本受阻',
};
export const zones = {
  core: '核心数据', sources: '来源原件', warehouse: '数据仓库', knowledge: '知识库',
  analytics: '分析数据', artifacts: '研究成果', runtime: '运行数据', cache: '缓存',
  temporary: '临时文件', logs: '日志', backup: '备份',
};
const services = {
  web: '网页服务', runtime: '运行服务', scheduler: '调度器', connector: '连接器', executor: '执行器',
  knowledge: '知识服务', harness: '外部执行服务', renderer: '渲染服务',
};
export const kinds = {
  dataset: '数据集', watchlist: '自选列表', analysis: '分析', automation: '自动化',
  report: '报告', history: '历史资料', delivery: '交付',
};
export function reference(value: unknown, count: number) {
  if (typeof value !== 'string') return unknown;
  const [type, key, extra] = value.split('.');
  if (extra !== undefined) return unknown;
  if (key === undefined) return label({bridge:'设备桥', environment:'环境', storage:'存储', business:'业务影响'}, type);
  if (type === 'device' && /^(0|[1-9]\d*)$/.test(key) && Number(key) < count) return `设备 ${Number(key)+1}`;
  if (type === 'storage') return label(zones, key);
  if (type === 'service') return label(services, key);
  if (type === 'business') return label(kinds, key);
  return unknown;
}
export const validCount = (x: unknown): x is number => typeof x === 'number' && Number.isSafeInteger(x) && x >= 0;
export function capacity(value: unknown, state: unknown) {
  if (!validCount(value) || !['verified', 'low_space', 'online'].some(s => s === state)) return unknown;
  const units = ['B', 'KiB', 'MiB', 'GiB', 'TiB', 'PiB'];
  let index = 0;
  let amount = value;
  while (amount >= 1024 && index < units.length - 1) { amount /= 1024; index++; }
  return `${Number(amount.toFixed(1))} ${units[index]}`;
}
export type Diagnostics = {
  health: string; facts: Row; storage: Row; devices: Row[]; impact: Row[];
  check_first: unknown[]; unknown: unknown[];
};
export function isDiagnostics(x: unknown): x is Diagnostics {
  return isRow(x) && isRow(x.facts) && isRow(x.storage) && typeof x.health === 'string'
    && Array.isArray(x.devices) && x.devices.every(isRow) && Array.isArray(x.impact) && x.impact.every(isRow)
    && Array.isArray(x.check_first) && Array.isArray(x.unknown);
}
export function isImpact(x: unknown): x is {tasks: Row[]} {
  return isRow(x) && Array.isArray(x.tasks) && x.tasks.every(t => isRow(t) && typeof t.run_id === 'string'
    && !!t.run_id && Array.isArray(t.actions));
}
export async function readSystem(path: string, userId: string, signal: AbortSignal) {
  if (!userId.trim()) return {error: '请重新登录'};
  if (!/^(\/[a-z0-9][a-z0-9_-]{0,31}){0,4}\/api\/server\/system\/(impact|diagnostics)$/.test(path)) {
    return {error: '系统地址无效'};
  }
  try {
    const response = await fetch(path, {method: 'GET', credentials: 'same-origin', redirect: 'error', cache: 'no-store',
      headers: {'X-RWB-Page-User': userId}, signal});
    if (response.status === 401) return {denied: true, error: '账号已变更，请重新登录'};
    if (response.status === 403) return {denied: true, error: '当前账号无权查看'};
    if (response.ok) {
      const data: unknown = await response.json();
      if (path.endsWith('/impact') ? isImpact(data) : isDiagnostics(data)) return {data};
    }
  } catch {
    // Never expose an upstream response, exception, or private base path.
  }
  return {error: '暂时无法读取，请刷新重试'};
}
