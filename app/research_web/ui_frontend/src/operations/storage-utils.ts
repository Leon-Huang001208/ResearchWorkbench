export function parseStorageBytes(sizeLabel: string): number {
  const m = String(sizeLabel || '').trim().match(/^([\d.]+)\s*(B|KB|MB|GB|TB)$/i);
  if (!m) return 0;
  const n = Number(m[1]);
  const unit = m[2].toUpperCase();
  const mult: Record<string, number> = {
    B: 1,
    KB: 1024,
    MB: 1024 ** 2,
    GB: 1024 ** 3,
    TB: 1024 ** 4,
  };
  return Number.isFinite(n) ? n * (mult[unit] || 1) : 0;
}

export function formatStorageBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
  if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${Math.round(bytes)} B`;
}

export function parseSnapshotCount(label: string): number {
  const m = String(label || '').match(/(\d+(?:\.\d+)?)/);
  return m ? Number(m[1]) : 0;
}

export function formatSharePct(part: number, total: number): string {
  if (!Number.isFinite(part) || !Number.isFinite(total) || total <= 0 || part <= 0) return '0%';
  const raw = (part / total) * 100;
  if (raw < 1) return '<1%';
  return raw >= 10 ? `${Math.round(raw)}%` : `${raw.toFixed(1)}%`;
}

export interface AccountQuotaSnapshot {
  usedBytes: number;
  quotaBytes: number;
  status: 'normal' | 'warning' | 'exceeded';
  isPrimary: boolean;
}

export function readAccountQuotaFromGlobal(accountOverride?: unknown): AccountQuotaSnapshot | null {
  const source = (accountOverride ??
    (globalThis as { __RWB_ACCOUNT__?: unknown }).__RWB_ACCOUNT__) as
    | {
        primary?: unknown;
        storage_used_bytes?: unknown;
        storage_quota_bytes?: unknown;
        quota_status?: unknown;
      }
    | null
    | undefined;
  if (!source || typeof source !== 'object') return null;
  const used = source.storage_used_bytes;
  const quota = source.storage_quota_bytes;
  if (typeof used !== 'number' || !Number.isFinite(used) || used < 0) return null;
  if (typeof quota !== 'number' || !Number.isFinite(quota) || quota <= 0) return null;
  const isPrimary = source.primary === true;
  const rawStatus = source.quota_status;
  const ratio = used / quota;
  const status: 'normal' | 'warning' | 'exceeded' = isPrimary
    ? 'normal'
    : rawStatus === 'exceeded' || ratio >= 1
      ? 'exceeded'
      : rawStatus === 'warning' || ratio >= 0.8
        ? 'warning'
        : 'normal';
  return { usedBytes: used, quotaBytes: quota, status, isPrimary };
}

export function formatQuotaMb(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0';
  const mb = bytes / (1024 * 1024);
  if (mb >= 100) return mb.toFixed(0);
  return mb.toFixed(1);
}

export type CleanableCategoryId =
  | 'old_logs'
  | 'market_cache'
  | 'calendar_cache'
  | 'datasets'
  | 'report_workflow_history'
  | 'report_project_history';

export type LogRetentionHours = 24 | 168 | 720;

export interface CleanupItemEntry {
  id: string;
  label: string;
  meta?: string;
  bytes: number;
  files: number;
  modified_at?: number;
}

export interface CleanupGroupEntry {
  id: CleanableCategoryId;
  name: string;
  description: string;
  risk: 'safe' | 'caution';
  default_selected: boolean;
  bytes: number;
  files: number;
  item_count: number;
  truncated_count: number;
  skipped_active_logs: number;
  items: CleanupItemEntry[];
}

export function formatCleanupTime(epochSeconds?: number): string {
  if (!epochSeconds || !Number.isFinite(epochSeconds) || epochSeconds <= 0) return '--';
  const d = new Date(epochSeconds * 1000);
  if (Number.isNaN(d.getTime())) return '--';
  const now = new Date();
  const pad = (n: number) => String(n).padStart(2, '0');
  const mm = pad(d.getMonth() + 1);
  const dd = pad(d.getDate());
  if (d.getFullYear() !== now.getFullYear()) {
    return `${d.getFullYear()}-${mm}-${dd}`;
  }
  return `${mm}-${dd} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function withBaseOpsPath(path: string): string {
  const rawBase = (globalThis as { __RWB_BASE_PATH__?: string }).__RWB_BASE_PATH__ || '';
  const base = /^(\/[a-z0-9][a-z0-9_-]{0,31}){1,4}$/.test(rawBase) ? rawBase : '';
  if (!base || !path.startsWith('/') || path.startsWith('//')) return path;
  if (path === base || path.startsWith(`${base}/`)) return path;
  return `${base}${path}`;
}
