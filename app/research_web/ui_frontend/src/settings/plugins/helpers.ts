import type { Tone } from '../../components';
import {
  REQUEST_TIMEOUT_MS,
  type PluginComponent,
  type PluginItem,
  type PluginMcpTool,
  type PluginScope,
  type PluginWorkspaceUser,
} from './types';

export function asArray<T>(value: unknown): T[] {
  return Array.isArray(value) ? (value as T[]) : [];
}

export function readBasePath(): string {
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

export function withBase(path: string): string {
  const base = readBasePath();
  if (!base || !path.startsWith('/') || path.startsWith('//')) return path;
  if (path === base || path.startsWith(`${base}/`)) return path;
  return `${base}${path}`;
}

export function resolveUserId(account?: PluginWorkspaceUser | null): string {
  if (!account) return '';
  const fromAccount = typeof account.id === 'string' ? account.id.trim() : '';
  if (fromAccount) return fromAccount;
  const fromGlobal = (globalThis as { __RWB_USER_ID__?: string }).__RWB_USER_ID__;
  return typeof fromGlobal === 'string' ? fromGlobal.trim() : '';
}

export function resolveMessageTone(text: string): Tone {
  return /失败|未标为就绪|等待|未知|受限|停用/.test(String(text || '')) ? 'warning' : 'success';
}

export function resolveSupportTone(support?: string): Tone {
  if (support === 'supported') return 'success';
  if (support === 'limited') return 'warning';
  if (support === 'unsupported') return 'danger';
  return 'neutral';
}

export function resolveVersionBadge(
  row: PluginItem,
  isServerMode: boolean,
): { label: string; tone: Tone } {
  if (row.enabled) {
    return { label: isServerMode ? '批准分发' : '已启用投影', tone: 'success' };
  }
  if (row.state === 'superseded') {
    return { label: '旧会话保留', tone: 'warning' };
  }
  if (row.review) {
    return { label: '已审核', tone: 'info' };
  }
  return { label: '待审核', tone: 'neutral' };
}

export function isLocalMcpBlocked(component?: PluginComponent | null): boolean {
  return Boolean(
    component?.selection?.package_index != null &&
      (component.sandbox_available === false ||
        component.reason === 'mcp_managed_local_process_isolation_required'),
  );
}

export function filterPluginItems(
  items: PluginItem[],
  selectedDigest: string,
  tools: PluginMcpTool[],
  rawQuery: string,
): {
  query: string;
  filteredTools: PluginMcpTool[];
  filteredItems: PluginItem[];
} {
  const query = String(rawQuery || '').trim().toLocaleLowerCase();
  const filteredTools = query
    ? tools.filter((tool) =>
        [tool.name, tool.description]
          .filter(Boolean)
          .join(' ')
          .toLocaleLowerCase()
          .includes(query),
      )
    : tools;
  const filteredItems = query
    ? items.filter((row) => {
        const hay = [
          row.name,
          row.version,
          row.digest,
          ...asArray<PluginComponent>(row.components).map((c) => `${c.kind || ''} ${c.key || ''}`),
        ]
          .filter(Boolean)
          .join(' ')
          .toLocaleLowerCase();
        if (hay.includes(query)) return true;
        return row.digest === selectedDigest && filteredTools.length > 0;
      })
    : items;
  return { query, filteredTools, filteredItems };
}

export function readAndClearSecretFields(
  form: HTMLFormElement,
  fieldNames: string[],
): Record<string, string> {
  const inputs = Array.from(form.querySelectorAll<HTMLInputElement>('input'));
  const result: Record<string, string> = {};
  let fd: FormData | null = null;
  if (typeof FormData === 'function') {
    try {
      fd = new FormData(form);
    } catch {
      fd = null;
    }
  }
  for (const fieldName of fieldNames) {
    const target = inputs.find(
      (el) => el.name === fieldName || el.getAttribute?.('name') === fieldName,
    );
    let val = target ? String(target.value || '') : '';
    if (!val && fd) {
      const fromFd = fd.get(fieldName);
      if (typeof fromFd === 'string') val = fromFd;
      fd.delete(fieldName);
    }
    result[fieldName] = val;
  }
  for (const input of inputs) {
    if (
      input.type === 'password' ||
      input.classList?.contains?.('rwb-secret-field') ||
      fieldNames.includes(input.name) ||
      fieldNames.includes(input.getAttribute?.('name') || '')
    ) {
      input.value = '';
    }
  }
  return result;
}

export function sourcePrefixForScope(isServerMode: boolean, targetScope: PluginScope): string {
  return isServerMode ? `/api/server/plugins/${targetScope}` : '/api/research/plugins';
}

export function resolveMcpComponentsFor(
  digest: string,
  allItems: PluginItem[],
  allRuntimeItems: PluginItem[],
): PluginComponent[] {
  const runtime = allRuntimeItems.find((row) => row.digest === digest);
  const item = allItems.find((row) => row.digest === digest);
  const projected = runtime || item;
  return asArray<PluginComponent>(projected?.components).filter(
    (component) => component.kind === 'mcp' && component.selection,
  );
}

export function resolveCurrentMcpKey(
  digest: string,
  explicitKey: string,
  allItems: PluginItem[],
  allRuntimeItems: PluginItem[],
): string {
  const comps = resolveMcpComponentsFor(digest, allItems, allRuntimeItems);
  return comps.find((c) => c.key === explicitKey)?.key || comps[0]?.key || '';
}

export async function requestPluginJson({
  fetcher,
  isServerMode,
  userId,
  logEvent,
  path,
  method = 'GET',
  body,
  externalSignal,
}: {
  fetcher?: typeof fetch;
  isServerMode: boolean;
  userId: string;
  logEvent: (eventName: string, payload?: Record<string, unknown>) => void;
  path: string;
  method?: string;
  body?: unknown;
  externalSignal?: AbortSignal;
}): Promise<Record<string, unknown>> {
  const fetchFn = fetcher || (typeof fetch === 'function' ? fetch.bind(globalThis) : null);
  if (!fetchFn) {
    throw new Error('当前环境不支持网络请求。');
  }
  const abort = typeof AbortController === 'function' ? new AbortController() : null;
  const timer = abort ? globalThis.setTimeout(() => abort.abort(), REQUEST_TIMEOUT_MS) : null;
  const onExternalAbort = () => {
    if (timer !== null) globalThis.clearTimeout(timer);
    abort?.abort();
  };
  if (externalSignal) {
    if (externalSignal.aborted) abort?.abort();
    else externalSignal.addEventListener('abort', onExternalAbort, { once: true });
  }
  const isForm = typeof FormData === 'function' && body instanceof FormData;
  const headers: Record<string, string> = {
    ...(isServerMode ? { 'X-RWB-Page-User': userId } : {}),
    ...(!isForm && body !== undefined ? { 'Content-Type': 'application/json' } : {}),
  };
  try {
    const response = await fetchFn(withBase(path), {
      method,
      credentials: 'same-origin',
      cache: 'no-store',
      ...(abort ? { signal: abort.signal } : {}),
      headers,
      ...(body !== undefined ? { body: isForm ? (body as BodyInit) : JSON.stringify(body) } : {}),
    });
    const value = (await response.json()) as Record<string, unknown>;
    if (!response.ok) {
      const errObj = value?.error as { message?: string; code?: string } | undefined;
      const errMsg =
        errObj?.message ||
        (typeof value?.reason === 'string' ? value.reason : '') ||
        errObj?.code ||
        `请求未完成（${response.status}）`;
      const err = new Error(errMsg) as Error & { code?: string };
      err.code =
        errObj?.code ||
        (typeof value?.status === 'string' ? value.status : '') ||
        'plugin_request_failed';
      throw err;
    }
    return value;
  } catch (err) {
    const typedErr = err as Error & { code?: string };
    logEvent('plugin_workspace_request_failed', {
      method,
      code: typedErr?.code || 'network_unknown',
    });
    if (typedErr?.code) throw typedErr;
    throw new Error('请求结果尚未确认。请刷新状态核实；系统不会自动重试安装或授权。');
  } finally {
    if (timer !== null) globalThis.clearTimeout(timer);
    if (externalSignal) externalSignal.removeEventListener('abort', onExternalAbort);
  }
}
