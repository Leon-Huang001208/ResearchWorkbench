export interface Revision {
  sha: string;
  task_id?: string;
  origin: string;
  at: number;
  workbook?: string;
  affected?: number;
  objects?: string[];
  matched?: number;
  missing?: number;
}

export interface Assignment {
  sent?: boolean;
  task_id: string;
  filename: string;
  revision: string;
  object_id: string;
  instruction: string;
  grant_id: string;
}

export interface Period {
  id: string;
  workflow: string;
  period: string;
  updated: number;
  status: string;
  final: string;
  missing: string[];
  notes: string;
  artifacts: string[];
  editor?: {
    assignment?: Assignment;
    source?: string;
    versions: Record<string, Revision[]>;
    reviews: Array<{ at: number; decision: string; notes: string }>;
  };
}

export interface ReportObject {
  id: string;
  group: string;
  label: string;
  value: string;
  kind: string;
  bold?: boolean;
  size?: number;
  after?: number;
  align?: string;
  formula?: string;
  source?: string;
}

export interface DraftFile {
  webhook?: {host: string; id: string} | null;
  revision: string;
  run: Period;
  items: ReportObject[];
  hasFormulas: boolean;
}

export interface OfficeConflict {
  id: string;
  label: string;
  web: string;
  office: string;
}

export function hasOfficeChangesSince(revisions: Revision[], base: string) {
  const index = revisions.map(v => v.sha).lastIndexOf(base);
  return index < 0 || revisions.slice(index + 1).some(v => v.origin === 'office');
}

export async function reportRequest<T>(url: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  headers.set('Accept', 'application/json');
  const user = (globalThis as { __RWB_USER_ID__?: string }).__RWB_USER_ID__;
  if (user) headers.set('X-RWB-Page-User', user);
  if (options.body || options.method === 'DELETE') {
    headers.set('X-Research-User-Action', '?1');
    if (!(options.body instanceof FormData)) headers.set('Content-Type', 'application/json');
  }
  const response = await fetch(url, { ...options, headers, credentials: 'same-origin', cache: 'no-store' });
  const result = await response.json();
  if (!response.ok) {
    const error = new Error(result.error?.message || result.message || (typeof result.detail === 'string' && result.detail) ||
      (response.status === 409 ? '稿件版本已变化，请重新核对' : '报告请求失败，HTTP ' + response.status));
    throw Object.assign(error, {code: result.error?.code});
  }
  return result;
}

export async function fileDigest(file: File) {
  const bytes = await crypto.subtle.digest('SHA-256', await file.arrayBuffer());
  return Array.from(new Uint8Array(bytes), byte => byte.toString(16).padStart(2, '0')).join('');
}

export type OfficeHandle = {
  getFile(): Promise<File>;
  createWritable(): Promise<{ write(blob: Blob): Promise<void>; close(): Promise<void>; abort(): Promise<void> }>;
};

export const pickOfficeFile = (globalThis as {
  showSaveFilePicker?: (options: { suggestedName: string }) => Promise<OfficeHandle>;
}).showSaveFilePicker?.bind(globalThis);

export async function writeOfficeCopy(handle: OfficeHandle, url: string, expected: string, previous?: string) {
  const resp = await fetch(url, { credentials: 'same-origin', cache: 'no-store' });
  if (!resp.ok) throw new Error('读取当前版本失败');
  const data = await resp.blob();
  if (await fileDigest(new File([data], 'draft')) !== expected) throw new Error('原稿版本已变化');
  const writer = await handle.createWritable();
  try {
    await writer.write(data);
    if (previous && await fileDigest(await handle.getFile()) !== previous) {
      throw new Error('本机副本刚刚更新，请重试以合并新修改');
    }
    await writer.close();
  } catch (error) {
    await writer.abort().catch(() => undefined);
    throw error;
  }
}
