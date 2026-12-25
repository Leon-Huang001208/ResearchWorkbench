export type Row = Record<string, unknown>;
export const isRow = (x: unknown): x is Row => !!x && typeof x === 'object' && !Array.isArray(x);
export const unknown = '未确认';
export const unknownCausality = '未知 (依赖链不完整)';

export function label(map: Record<string, string>, value: unknown) {
  return typeof value === 'string' && Object.hasOwn(map, value) ? map[value] : unknown;
}

export const impactStates: Record<string, string> = {
  failed: '失败',
  blocked_version: '版本受阻',
  interrupted: '中断',
  blocked: '已阻断',
  incomplete: '不完整',
  invalid: '无效',
  disconnected: '连接中断',
  action_required: '待处理',
};

export const impactReasons: Record<string, string> = {
  service_stopped: '服务停止',
  service_restarted: '服务重启',
  blocked_version: '锁定版本不可用',
  report_failed: '报告运行失败',
  discovery_not_accepted: '跟踪结果未通过验收',
  discovery_previous_run_unconfirmed: '上次跟踪运行尚未确认',
  discovery_daily_model_limit: '已达每日模型调用上限',
  discovery_execution_unknown: '跟踪执行结果未知',
  discovery_execution_not_accepted: '跟踪执行未获接受',
  session_failed: '会话失败',
  session_interrupted: '会话中断',
  session_blocked: '会话受阻',
  session_incomplete: '会话不完整',
  session_invalid: '会话无效',
  session_disconnected: '会话连接中断',
  session_blocked_version: '会话版本受阻',
};

export const impactActions: Record<string, string> = {
  view_report: '查看报告',
  retry: '重试研究',
};

export const zones: Record<string, string> = {
  core: '核心数据',
  sources: '来源原件',
  warehouse: '数据仓库',
  knowledge: '知识库',
  analytics: '分析数据',
  artifacts: '研究成果',
  runtime: '运行数据',
  cache: '缓存',
  temporary: '临时文件',
  logs: '日志',
  backup: '备份',
};

const services: Record<string, string> = {
  web: '网页服务',
  runtime: '运行服务',
  scheduler: '调度器',
  connector: '连接器',
  executor: '执行器',
  knowledge: '知识服务',
  harness: '外部执行服务',
  renderer: '渲染服务',
};

export const kinds: Record<string, string> = {
  dataset: '数据集',
  watchlist: '自选列表',
  analysis: '分析',
  automation: '自动化',
  report: '报告',
  history: '历史资料',
  delivery: '交付',
};

export const retentionCategories: Record<string, string> = {
  attachments: '上传附件',
  datasets: '数据集快照',
  artifacts: '研究产物',
  report_projects: '报告项目',
  report_workflows: '报告工作流',
  logs: '运行日志',
  dsh_source: 'DSH 源缓存',
};

export const warehouseParts: Record<string, string> = {
  originals_bytes: '来源原件',
  partitions_bytes: '分区数据',
  catalog_bytes: '目录元数据',
  staging_bytes: '暂存区',
};

export const recoveryLevels: Record<string, string> = {
  object: '单对象级',
  project: '项目级',
  module: '模块级',
  workspace: '工作空间级',
  system: '系统级',
};

export const recoveryCoverageLabels: Record<string, string> = {
  metadata_only: '仅元数据（未拷贝原件证据）',
  event_manifest: '事件清单快照',
  unknown: '未确认',
};

export const recoverySchedulerLabels: Record<string, string> = {
  exclusive: '单宿主独占（已隔离旧宿主）',
  multiple_owners: '检测到多宿主并发持有',
  inactive: '当前无活动调度宿主',
  wrong_device: '运行在非预期设备',
  previous_unfenced: '旧宿主尚未确认隔离',
  unknown: '未确认',
};

export const recoveryCheckLabels: Record<string, string> = {
  integrity: '完整性校验',
  consistent: '一致性校验',
  restored: '隔离恢复演练',
  originals: '业务原件完好',
  reconciled: '资格与状态对账',
};

export const versionKinds: Record<string, string> = {
  report_workflow: '报告工作流',
  skill: '研究技能',
  workflow: '通用工作流',
  dossier_scan: '档案扫描',
};

export const versionLockLabels: Record<string, string> = {
  unchanged: '锁定未变更',
  content_changed: '目录内容已变更',
  removed: '目录目标已移除',
  unknown: '证据不足（未知）',
};

export function reference(value: unknown, count: number) {
  if (typeof value !== 'string') return unknown;
  const [type, key, extra] = value.split('.');
  if (extra !== undefined) return unknown;
  if (key === undefined) return label({ bridge: '设备桥', environment: '环境', storage: '存储', business: '业务影响' }, type);
  if (type === 'device' && /^(0|[1-9]\d*)$/.test(key) && Number(key) < count) return `设备 ${Number(key) + 1}`;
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
  while (amount >= 1024 && index < units.length - 1) {
    amount /= 1024;
    index++;
  }
  return `${Number(amount.toFixed(1))} ${units[index]}`;
}

export function formatBytes(value: unknown): string {
  if (!validCount(value)) return '--';
  const units = ['B', 'KiB', 'MiB', 'GiB', 'TiB', 'PiB'];
  let index = 0;
  let amount = value;
  while (amount >= 1024 && index < units.length - 1) {
    amount /= 1024;
    index++;
  }
  return `${Number(amount.toFixed(1))} ${units[index]}`;
}

export function formatSignedBytes(value: unknown): string {
  if (typeof value !== 'number' || !Number.isSafeInteger(value)) return '--';
  if (value === 0) return '0 B';
  const sign = value > 0 ? '+' : '-';
  return `${sign}${formatBytes(Math.abs(value))}`;
}

export function formatDurationSeconds(value: unknown): string {
  if (!validCount(value)) return '--';
  if (value < 60) return `${value} 秒`;
  if (value < 3600) return `${Math.floor(value / 60)} 分 ${value % 60} 秒`;
  if (value < 86400) return `${(value / 3600).toFixed(1)} 小时`;
  return `${(value / 86400).toFixed(1)} 天`;
}

export type Diagnostics = {
  health: string;
  facts: Row;
  storage: Row;
  devices: Row[];
  impact: Row[];
  check_first: unknown[];
  unknown: unknown[];
};

export type BusinessSnapshot = {
  read_only: boolean;
  environment: string;
  services: Row;
  business: Row;
};

export type RetentionPreview = {
  read_only: boolean;
  inventory_bytes: number | null;
  growth_bytes: Record<string, number | null>;
  temporary_candidate_bytes: number | null;
  review_bytes: number | null;
  protected_bytes: number | null;
  cache_excess_bytes: number | null;
  estimates: {
    operations: Record<string, number>;
    warehouse: Record<string, number> | null;
    account?: {
      storage_used_bytes: number;
      storage_quota_bytes: number;
    };
  };
};

export type RecoveryAssessment = {
  read_only: boolean;
  level: string;
  backup: string;
  coverage: string;
  backup_age_seconds: number | null;
  drill_age_seconds: number | null;
  drill_seconds: number | null;
  checks: Record<string, string>;
  rpo: string;
  drill_rto: string;
  reconciliation_required_at_backup: boolean | null;
  authorization: string;
  scheduler: string;
  needs_review: boolean;
};

export type VersionLockItem = {
  automation_id: string;
  kind: string;
  locked_version: number | null;
  enabled: boolean | null;
  lock: string;
};

export type VersionsImpact = {
  read_only: boolean;
  scope: string;
  items: VersionLockItem[];
};

export function isDiagnostics(x: unknown): x is Diagnostics {
  return (
    isRow(x) &&
    isRow(x.facts) &&
    isRow(x.storage) &&
    typeof x.health === 'string' &&
    Array.isArray(x.devices) &&
    x.devices.every(isRow) &&
    Array.isArray(x.impact) &&
    x.impact.every(isRow) &&
    Array.isArray(x.check_first) &&
    Array.isArray(x.unknown)
  );
}

export function isImpact(x: unknown): x is { tasks: Row[] } {
  return (
    isRow(x) &&
    Array.isArray(x.tasks) &&
    x.tasks.every(t => isRow(t) && typeof t.run_id === 'string' && !!t.run_id && Array.isArray(t.actions))
  );
}

export function isBusinessSnapshot(x: unknown): x is BusinessSnapshot {
  return (
    isRow(x) &&
    x.read_only === true &&
    typeof x.environment === 'string' &&
    isRow(x.services) &&
    isRow(x.business)
  );
}

export function isRetentionPreview(x: unknown): x is RetentionPreview {
  return (
    isRow(x) &&
    x.read_only === true &&
    isRow(x.growth_bytes) &&
    isRow(x.estimates) &&
    isRow(x.estimates.operations)
  );
}

export function isRecoveryAssessment(x: unknown): x is RecoveryAssessment {
  return (
    isRow(x) &&
    x.read_only === true &&
    typeof x.level === 'string' &&
    typeof x.backup === 'string' &&
    typeof x.coverage === 'string' &&
    isRow(x.checks) &&
    typeof x.rpo === 'string' &&
    typeof x.drill_rto === 'string' &&
    typeof x.authorization === 'string' &&
    typeof x.scheduler === 'string' &&
    typeof x.needs_review === 'boolean'
  );
}

export function isVersionsImpact(x: unknown): x is VersionsImpact {
  return (
    isRow(x) &&
    x.read_only === true &&
    typeof x.scope === 'string' &&
    Array.isArray(x.items) &&
    x.items.every(
      item =>
        isRow(item) &&
        typeof item.automation_id === 'string' &&
        typeof item.kind === 'string' &&
        typeof item.lock === 'string',
    )
  );
}

export function impactReasonDisplay(value: unknown): { text: string; proven: boolean } {
  if (typeof value === 'string' && Object.hasOwn(impactReasons, value)) {
    return { text: impactReasons[value], proven: true };
  }
  return { text: unknownCausality, proven: false };
}

export async function readSystem(path: string, userId: string, signal: AbortSignal) {
  if (!userId.trim()) return { error: '请重新登录' };
  if (!/^(\/[a-z0-9][a-z0-9_-]{0,31}){0,4}\/api\/server\/system\/(impact|diagnostics)$/.test(path)) {
    return { error: '系统地址无效' };
  }
  try {
    const response = await fetch(path, {
      method: 'GET',
      credentials: 'same-origin',
      redirect: 'error',
      cache: 'no-store',
      headers: { 'X-RWB-Page-User': userId },
      signal,
    });
    if (response.status === 401) return { denied: true, error: '账号已变更，请重新登录' };
    if (response.status === 403) return { denied: true, error: '当前账号无权查看' };
    if (response.ok) {
      const data: unknown = await response.json();
      if (path.endsWith('/impact') ? isImpact(data) : isDiagnostics(data)) return { data };
    }
  } catch {
    // Never expose an upstream response, exception, or private base path.
  }
  return { error: '暂时无法读取，请刷新重试' };
}

export type SystemEndpointResult<T> = {
  data?: T;
  denied?: boolean;
  unavailable?: boolean;
  error?: string;
};

export async function readSystemEndpoint<T>(
  path: string,
  userId: string,
  signal: AbortSignal,
  validator: (x: unknown) => x is T,
): Promise<SystemEndpointResult<T>> {
  if (!userId.trim()) return { error: '请重新登录' };
  if (
    !/^(\/[a-z0-9][a-z0-9_-]{0,31}){0,4}\/api\/server\/system\/(impact|diagnostics|business|inventory|retention|recovery|versions)$/.test(
      path,
    )
  ) {
    return { error: '系统地址无效' };
  }
  try {
    const response = await fetch(path, {
      method: 'GET',
      credentials: 'same-origin',
      redirect: 'error',
      cache: 'no-store',
      headers: { 'X-RWB-Page-User': userId },
      signal,
    });
    if (response.status === 401) return { denied: true, error: '账号已变更，请重新登录' };
    if (response.status === 403) return { denied: true, error: '当前账号无权查看' };
    if (response.status === 503) {
      return { unavailable: true, error: '该只读系统数据源当前未配置或暂不可用' };
    }
    if (response.ok) {
      const data: unknown = await response.json();
      if (validator(data)) return { data };
    }
  } catch {
    // Never expose an upstream response, exception, or private base path.
  }
  return { error: '暂时无法读取，请刷新重试' };
}
