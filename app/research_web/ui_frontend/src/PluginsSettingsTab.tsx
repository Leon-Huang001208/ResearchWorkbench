import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ChangeEvent,
  type FormEvent,
} from 'react';
import {
  Badge,
  Button,
  CopyableCode,
  GlassModal,
  RefreshButton,
  SecretInput,
  SegmentedControl,
  StateView,
  StatusBanner,
  TightSelect,
  type Tone,
} from './components';
import { ShellIcon } from './icons';

export type PluginScope = 'shared' | 'personal';

export interface PluginWorkspaceUser {
  id?: string;
  username?: string;
  role?: string;
  primary?: boolean;
}

export interface PluginComponentIssue {
  code: string;
  message: string;
}

export interface PluginComponentSelection {
  package_index?: number | null;
  remote_index?: number | null;
  server_version?: string;
}

export interface PluginCredentialSupport {
  resource: string;
  slot: string;
}

export interface PluginComponent {
  kind: string;
  key: string;
  support?: string;
  ready?: boolean;
  reason?: string;
  sandbox_available?: boolean;
  selection?: PluginComponentSelection | null;
  credential_support?: PluginCredentialSupport | null;
  issues?: PluginComponentIssue[];
}

export interface PluginFileEntry {
  path: string;
  bytes?: number | string | null;
  sha256: string;
}

export interface PluginItem {
  digest: string;
  name: string;
  version: string;
  enabled?: boolean;
  approved_for_sessions?: boolean;
  state?: string;
  review?: Record<string, unknown> | null;
  permissions?: string[];
  components?: PluginComponent[];
  file_inventory?: PluginFileEntry[];
}

export interface PluginSessionItem {
  id: string;
  title?: string;
}

export interface PluginPendingReview {
  id: string;
  owner: string;
  component: string;
  snapshot: unknown;
}

export interface PluginMcpTool {
  name: string;
  description?: string;
  schema_sha256?: string;
  risk_tier?: string;
}

export interface PluginMcpPreview {
  confirmation_token?: string;
  plan?: {
    environment_names?: string[];
    [key: string]: unknown;
  };
  [key: string]: unknown;
}

export interface PluginMcpSnapshot {
  fingerprint?: unknown;
  capabilities?: {
    tools?: PluginMcpTool[];
  };
  [key: string]: unknown;
}

export interface PluginMcpApproval {
  id: string;
  session_id: string;
  tool_name: string;
  version: string;
  status: string;
}

export interface PluginMcpCredentialStatus {
  configured?: boolean;
  resource?: string;
  slot?: string;
}

export interface PluginMcpEvaluationEntry {
  subject: string;
  query: string;
  tool_name: string;
  arguments?: unknown;
  credits: number;
}

export interface PluginMcpEvaluationPreview {
  cutoff: string;
  calls: number;
  max_credits: number;
  catalog_sha256?: string;
  entries: PluginMcpEvaluationEntry[];
}

export interface PluginMcpBudget {
  id: string;
  session_id: string;
  [key: string]: unknown;
}

export interface PluginsSettingsTabProps {
  currentAccount?: PluginWorkspaceUser | null;
  fetcher?: typeof fetch;
  logger?: (event: string, payload?: Record<string, unknown>) => void;
}

export const PLUGIN_SUPPORT_LABELS: Record<string, string> = {
  supported: '支持',
  limited: '有限支持',
  unsupported: '不支持',
};

export const PLUGIN_REASON_LABELS: Record<string, string> = {
  mcp_offline_python_sandbox_required:
    '仅支持 macOS 离线 Python MCP；禁网络、子进程与供应商凭据，需独立沙箱权限审核',
  mcp_managed_local_process_isolation_required:
    '受管本地 MCP 缺少操作系统进程隔离，保持停用；可使用固定远程端点',
  review_required: '等待本版本权限审核',
  native_discovery_pending: '等待 DSH 确认发现原生能力',
  native_preview_confirmation_required: '等待原生安装预览与确认',
  native_tool_session_authorization_required: '实际工具仍需当前会话授权',
  native_validation_failed: '未通过现有能力校验',
  component_path_missing: '声明的组件路径不存在',
  component_declaration_unsupported: '组件声明格式尚未适配',
  host_hook_scripts_require_os_sandbox_and_event_review: '当前宿主 Hook 尚未适配，保持停用',
  hook_semantics_unsupported: '此 Hook 事件或行为尚未适配',
  os_sandbox_unavailable: '当前平台缺少操作系统沙箱，保持停用',
  macos_seatbelt_shell_builtins_only: 'macOS 沙箱 Shell 子集，禁网络与外部进程',
  host_specific_extension: '宿主专用扩展尚未适配',
  host_execution_or_configuration_unsupported: '宿主执行或配置变更尚未适配',
  native_registry_selection_required: '需要映射到原生固定版本 Registry 安装',
  plugin_instruction_semantics_unsupported: '指令含未适配的宿主权限或执行语法',
};

const SCOPE_OPTIONS = [
  { value: 'shared', label: '管理员共享' },
  { value: 'personal', label: '个人' },
] as const;

const RISK_TIER_OPTIONS: ReadonlyArray<readonly [string, string]> = [
  ['read_only', 'read_only'],
  ['private_data', 'private_data'],
  ['external_write_high_risk', 'external_write_high_risk'],
];

const MAX_ZIP_BYTES = 10 * 1024 * 1024;
const REQUEST_TIMEOUT_MS = 180_000;

function asArray<T>(value: unknown): T[] {
  return Array.isArray(value) ? (value as T[]) : [];
}

function readBasePath(): string {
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

function withBase(path: string): string {
  const base = readBasePath();
  if (!base || !path.startsWith('/') || path.startsWith('//')) return path;
  if (path === base || path.startsWith(`${base}/`)) return path;
  return `${base}${path}`;
}

function resolveUserId(account?: PluginWorkspaceUser | null): string {
  if (!account) return '';
  const fromAccount = typeof account.id === 'string' ? account.id.trim() : '';
  if (fromAccount) return fromAccount;
  const fromGlobal = (globalThis as { __RWB_USER_ID__?: string }).__RWB_USER_ID__;
  return typeof fromGlobal === 'string' ? fromGlobal.trim() : '';
}

function resolveMessageTone(text: string): Tone {
  return /失败|未标为就绪|等待|未知|受限|停用/.test(String(text || '')) ? 'warning' : 'success';
}

function resolveSupportTone(support?: string): Tone {
  if (support === 'supported') return 'success';
  if (support === 'limited') return 'warning';
  if (support === 'unsupported') return 'danger';
  return 'neutral';
}

function resolveVersionBadge(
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

function readAndClearSecretFields(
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

interface McpScopedState {
  mcpKey: string;
  mcpPreview: PluginMcpPreview | null;
  mcpSnapshot: PluginMcpSnapshot | null;
  mcpApprovals: PluginMcpApproval[];
  approvalSessionId: string;
  mcpCredential: PluginMcpCredentialStatus | null;
  mcpCandidate: { status?: string } | null;
  mcpEvaluationPreview: PluginMcpEvaluationPreview | null;
  mcpEvaluationCutoff: string;
  mcpBudget: PluginMcpBudget | null;
}

const EMPTY_MCP_STATE: McpScopedState = {
  mcpKey: '',
  mcpPreview: null,
  mcpSnapshot: null,
  mcpApprovals: [],
  approvalSessionId: '',
  mcpCredential: null,
  mcpCandidate: null,
  mcpEvaluationPreview: null,
  mcpEvaluationCutoff: '',
  mcpBudget: null,
};

export function PluginsSettingsTab({
  currentAccount = null,
  fetcher,
  logger,
}: PluginsSettingsTabProps) {
  const isServerMode = Boolean(currentAccount);
  const userId = resolveUserId(currentAccount);
  const isAdmin = !currentAccount || currentAccount.role === 'admin';

  const [scope, setScope] = useState<PluginScope>('shared');
  const [items, setItems] = useState<PluginItem[]>([]);
  const [runtimeItems, setRuntimeItems] = useState<PluginItem[]>([]);
  const [sessions, setSessions] = useState<PluginSessionItem[]>([]);
  const [pending, setPending] = useState<PluginPendingReview[]>([]);
  const [selectedDigest, setSelectedDigest] = useState('');
  const [grants, setGrants] = useState<Set<string>>(() => new Set());
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [pluginQuery, setPluginQuery] = useState('');

  const [mcpState, setMcpState] = useState<McpScopedState>(EMPTY_MCP_STATE);
  const [riskDrafts, setRiskDrafts] = useState<Record<string, string>>({});
  const [toolSessionDrafts, setToolSessionDrafts] = useState<Record<string, string>>({});
  const [evalSessionId, setEvalSessionId] = useState<string | null>(null);
  const [evalConfirmed, setEvalConfirmed] = useState(false);
  const [uninstallConfirmOpen, setUninstallConfirmOpen] = useState(false);

  const [hasLoadedOnce, setHasLoadedOnce] = useState(false);
  const [busy, setBusy] = useState(false);
  const [mutating, setMutating] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const filterInputRef = useRef<HTMLInputElement | null>(null);

  // Refs for race-free stale-response cancellation & synchronous context reads
  const unmountedRef = useRef(false);
  const epochRef = useRef(0);
  const loadTicketRef = useRef(0);
  const busyRef = useRef(false);
  const activeAbortRef = useRef<AbortController | null>(null);

  const contextRef = useRef({
    scope,
    selectedDigest,
    mcpKey: mcpState.mcpKey,
    approvalSessionId: mcpState.approvalSessionId,
    items,
    runtimeItems,
    sessions,
    mcpApprovals: mcpState.mcpApprovals,
  });
  contextRef.current = {
    scope,
    selectedDigest,
    mcpKey: mcpState.mcpKey,
    approvalSessionId: mcpState.approvalSessionId,
    items,
    runtimeItems,
    sessions,
    mcpApprovals: mcpState.mcpApprovals,
  };

  const logEvent = useCallback(
    (eventName: string, payload?: Record<string, unknown>) => {
      if (logger) {
        logger(eventName, payload);
      }
    },
    [logger],
  );

  const sourcePrefixFor = useCallback(
    (targetScope: PluginScope) =>
      isServerMode ? `/api/server/plugins/${targetScope}` : '/api/research/plugins',
    [isServerMode],
  );

  const resolveMcpComponentsFor = useCallback(
    (digest: string, allItems: PluginItem[], allRuntimeItems: PluginItem[]) => {
      const runtime = allRuntimeItems.find((row) => row.digest === digest);
      const item = allItems.find((row) => row.digest === digest);
      const projected = runtime || item;
      return asArray<PluginComponent>(projected?.components).filter(
        (component) => component.kind === 'mcp' && component.selection,
      );
    },
    [],
  );

  const resolveCurrentMcpKey = useCallback(
    (
      digest: string,
      explicitKey: string,
      allItems: PluginItem[],
      allRuntimeItems: PluginItem[],
    ) => {
      const comps = resolveMcpComponentsFor(digest, allItems, allRuntimeItems);
      return comps.find((c) => c.key === explicitKey)?.key || comps[0]?.key || '';
    },
    [resolveMcpComponentsFor],
  );

  const resetMcpContext = useCallback(() => {
    setMcpState(EMPTY_MCP_STATE);
    setRiskDrafts({});
    setToolSessionDrafts({});
    setEvalSessionId(null);
    setEvalConfirmed(false);
    setUninstallConfirmOpen(false);
  }, []);

  const requestJson = useCallback(
    async (
      path: string,
      method = 'GET',
      body?: unknown,
      externalSignal?: AbortSignal,
    ): Promise<Record<string, unknown>> => {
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
    },
    [fetcher, isServerMode, logEvent, userId],
  );

  const loadWorkspaceData = useCallback(
    async ({
      preserveMessage = false,
      scopeOverride,
      expectedEpoch,
      signal,
    }: {
      preserveMessage?: boolean;
      scopeOverride?: PluginScope;
      expectedEpoch?: number;
      signal?: AbortSignal;
    } = {}) => {
      const targetScope = scopeOverride ?? contextRef.current.scope;
      const ticket = ++loadTicketRef.current;
      const startEpoch = expectedEpoch ?? epochRef.current;

      const results = await Promise.allSettled([
        requestJson(sourcePrefixFor(targetScope), 'GET', undefined, signal),
        requestJson('/api/research/plugins', 'GET', undefined, signal),
        requestJson('/api/research/sessions', 'GET', undefined, signal),
        isServerMode && isAdmin
          ? requestJson('/api/server/plugins/reviews/pending', 'GET', undefined, signal)
          : Promise.resolve({ items: [] }),
      ]);

      // Discard stale responses if unmounted, superseded by newer load, or scope/epoch changed
      if (
        unmountedRef.current ||
        ticket !== loadTicketRef.current ||
        startEpoch !== epochRef.current ||
        targetScope !== contextRef.current.scope
      ) {
        return;
      }

      if (results[0].status === 'rejected') {
        throw results[0].reason;
      }

      const nextItems = asArray<PluginItem>(results[0].value.items);
      const nextRuntimeItems =
        results[1].status === 'fulfilled' ? asArray<PluginItem>(results[1].value.items) : [];
      const nextSessions =
        results[2].status === 'fulfilled'
          ? asArray<PluginSessionItem>(results[2].value.items)
          : [];
      const nextPending =
        results[3].status === 'fulfilled'
          ? asArray<PluginPendingReview>(results[3].value.items)
          : [];

      const problems = results.slice(1).filter((result) => result.status === 'rejected');
      const deferredUpdates =
        results[1].status === 'fulfilled' &&
        results[1].value.deferred_updates &&
        typeof results[1].value.deferred_updates === 'object'
          ? Object.keys(results[1].value.deferred_updates as Record<string, unknown>)
          : [];

      setItems(nextItems);
      setRuntimeItems(nextRuntimeItems);
      setSessions(nextSessions);
      setPending(nextPending);

      if (deferredUpdates.length > 0) {
        setMessage(
          '插件更新等待当前 MCP 安全停用与空闲激活；已有会话继续使用仍获批准的固定版本。',
        );
      } else if (problems.length > 0) {
        setMessage('部分 Host/会话/审批状态读取失败，未标为就绪。');
      } else if (!preserveMessage) {
        setMessage('');
      }

      const curSelected = contextRef.current.selectedDigest;
      if (!nextItems.some((row) => row.digest === curSelected)) {
        const fallbackDigest = nextItems[0]?.digest || '';
        setSelectedDigest(fallbackDigest);
        contextRef.current.selectedDigest = fallbackDigest;
        setGrants(new Set());
        resetMcpContext();
      }

      const curApprovalSession = contextRef.current.approvalSessionId;
      if (curApprovalSession && !nextSessions.some((s) => s.id === curApprovalSession)) {
        setMcpState((prev) => ({ ...prev, approvalSessionId: '', mcpApprovals: [] }));
      }

      setHasLoadedOnce(true);
    },
    [isAdmin, isServerMode, requestJson, resetMcpContext, sourcePrefixFor],
  );

  const runOperation = useCallback(
    async (
      task: () => Promise<void>,
      {
        reloadAfter = true,
        clearMessage = true,
        allowConcurrentAbort = false,
        readOnly = false,
      }: {
        reloadAfter?: boolean;
        clearMessage?: boolean;
        allowConcurrentAbort?: boolean;
        readOnly?: boolean;
      } = {},
    ) => {
      if (busyRef.current && !allowConcurrentAbort) return;
      if (allowConcurrentAbort) {
        activeAbortRef.current?.abort();
      }
      const controller = typeof AbortController === 'function' ? new AbortController() : null;
      activeAbortRef.current = controller;
      const opEpoch = epochRef.current;

      busyRef.current = true;
      setBusy(true);
      if (!readOnly) setMutating(true);
      setError('');
      if (clearMessage) setMessage('');

      try {
        await task();
        if (!unmountedRef.current && opEpoch === epochRef.current && reloadAfter) {
          await loadWorkspaceData({
            preserveMessage: true,
            expectedEpoch: opEpoch,
            signal: controller?.signal,
          });
        }
      } catch (err) {
        if (!unmountedRef.current && opEpoch === epochRef.current) {
          setError(err instanceof Error ? err.message : '操作未完成，请刷新核实。');
        }
      } finally {
        if (activeAbortRef.current === controller) {
          activeAbortRef.current = null;
        }
        if (!unmountedRef.current && opEpoch === epochRef.current) {
          busyRef.current = false;
          setBusy(false);
          setMutating(false);
        }
      }
    },
    [loadWorkspaceData],
  );

  // Initial load & cleanup on unmount
  useEffect(() => {
    unmountedRef.current = false;
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    activeAbortRef.current = controller;
    const initEpoch = ++epochRef.current;

    busyRef.current = true;
    setBusy(true);
    setError('');

    void (async () => {
      try {
        await loadWorkspaceData({
          preserveMessage: false,
          expectedEpoch: initEpoch,
          signal: controller?.signal,
        });
      } catch (err) {
        if (!unmountedRef.current && initEpoch === epochRef.current) {
          setError(err instanceof Error ? err.message : '读取插件状态失败，请刷新重试。');
        }
      } finally {
        if (activeAbortRef.current === controller) activeAbortRef.current = null;
        if (!unmountedRef.current && initEpoch === epochRef.current) {
          busyRef.current = false;
          setBusy(false);
        }
      }
    })();

    return () => {
      unmountedRef.current = true;
      epochRef.current += 1;
      activeAbortRef.current?.abort();
      activeAbortRef.current = null;
    };
  }, [loadWorkspaceData]);

  // MCP API helper with strict stale-context cancellation
  const mcpCall = useCallback(
    async (action: string, body: Record<string, unknown> = {}) => {
      const snap = contextRef.current;
      const digest = snap.selectedDigest;
      const key = resolveCurrentMcpKey(digest, snap.mcpKey, snap.items, snap.runtimeItems);
      if (!key) {
        throw new Error('此版本没有可映射的 MCP 组件。');
      }
      const ticket = epochRef.current;
      const startScope = snap.scope;
      const prefix = isServerMode
        ? `/api/server/plugins/mcp/${digest}/${encodeURIComponent(key)}`
        : `/api/research/plugins/${digest}/mcp/${encodeURIComponent(key)}`;
      const value = await requestJson(`${prefix}/${action}`, 'POST', body);
      const after = contextRef.current;
      const afterKey = resolveCurrentMcpKey(
        after.selectedDigest,
        after.mcpKey,
        after.items,
        after.runtimeItems,
      );
      if (
        unmountedRef.current ||
        ticket !== epochRef.current ||
        startScope !== after.scope ||
        digest !== after.selectedDigest ||
        key !== afterKey
      ) {
        throw new Error('插件上下文已改变，请重新读取状态。');
      }
      return value;
    },
    [isServerMode, requestJson, resolveCurrentMcpKey],
  );

  // Derived filtered inventory & tools
  const tools = useMemo(
    () => asArray<PluginMcpTool>(mcpState.mcpSnapshot?.capabilities?.tools),
    [mcpState.mcpSnapshot],
  );

  const { query, filteredTools, filteredItems } = useMemo(
    () => filterPluginItems(items, selectedDigest, tools, pluginQuery),
    [items, selectedDigest, tools, pluginQuery],
  );

  const displayedItem = useMemo(() => {
    const exact = filteredItems.find((row) => row.digest === selectedDigest);
    if (exact) return exact;
    return query ? filteredItems[0] : items.find((row) => row.digest === selectedDigest);
  }, [filteredItems, items, query, selectedDigest]);

  const isSelectedActive = Boolean(displayedItem && displayedItem.digest === selectedDigest);
  const activeGrants = isSelectedActive ? grants : new Set<string>();
  const scopedMcp = isSelectedActive ? mcpState : EMPTY_MCP_STATE;
  const activeFilteredTools = isSelectedActive ? filteredTools : [];
  const activeTools = isSelectedActive ? tools : [];

  const runtimeItem = useMemo(
    () => runtimeItems.find((row) => row.digest === displayedItem?.digest),
    [runtimeItems, displayedItem?.digest],
  );
  const projected = runtimeItem || displayedItem;
  const itemPermissions = asArray<string>(displayedItem?.permissions);
  const allGranted = itemPermissions.every((grant) => activeGrants.has(grant));

  const mcpComponents = useMemo(
    () =>
      asArray<PluginComponent>(projected?.components).filter(
        (component) => component.kind === 'mcp' && component.selection,
      ),
    [projected],
  );
  const selectedMCP =
    mcpComponents.find((c) => c.key === scopedMcp.mcpKey) || mcpComponents[0] || null;
  const localMCPBlocked = isLocalMcpBlocked(selectedMCP);
  const showFilter = items.length + tools.length > 3 || query !== '';
  const hasOtherEnabledVersion = Boolean(
    displayedItem &&
      items.some(
        (row) =>
          row.name === displayedItem.name && row.enabled && row.digest !== displayedItem.digest,
      ),
  );
  const currentSourcePrefix = sourcePrefixFor(scope);

  const sessionOptions = useMemo<ReadonlyArray<readonly [string, string]>>(
    () => [
      ['', '选择当前用户的研究会话'],
      ...sessions.map((s): readonly [string, string] => [s.id, s.title || s.id]),
    ],
    [sessions],
  );

  const mcpComponentOptions = useMemo<ReadonlyArray<readonly [string, string]>>(
    () => mcpComponents.map((c): readonly [string, string] => [c.key, c.key]),
    [mcpComponents],
  );

  // Sync filtered selection immediately when filter changes so actions always hit the displayed plugin
  const applyQueryChange = useCallback(
    (nextRaw: string) => {
      setPluginQuery(nextRaw);
      const q = String(nextRaw || '').trim().toLocaleLowerCase();
      if (!q) {
        if (!contextRef.current.selectedDigest && items.length > 0) {
          const nextDigest = items[0].digest;
          epochRef.current += 1;
          setSelectedDigest(nextDigest);
          contextRef.current.selectedDigest = nextDigest;
          setGrants(new Set());
          resetMcpContext();
        }
        return;
      }
      const { filteredItems: nextFiltered } = filterPluginItems(
        items,
        contextRef.current.selectedDigest,
        tools,
        nextRaw,
      );
      if (!nextFiltered.some((row) => row.digest === contextRef.current.selectedDigest)) {
        const nextSelected = nextFiltered[0]?.digest || '';
        if (nextSelected !== contextRef.current.selectedDigest) {
          epochRef.current += 1;
          setSelectedDigest(nextSelected);
          contextRef.current.selectedDigest = nextSelected;
          setGrants(new Set());
          resetMcpContext();
        }
      }
    },
    [items, resetMcpContext, tools],
  );

  // Event handlers
  const handleReload = useCallback(() => {
    void runOperation(
      async () => {
        await loadWorkspaceData({
          preserveMessage: false,
          expectedEpoch: epochRef.current,
          signal: activeAbortRef.current?.signal,
        });
      },
      { reloadAfter: false, clearMessage: false, readOnly: true },
    );
  }, [loadWorkspaceData, runOperation]);

  const handleScopeChange = useCallback(
    (nextValue: string) => {
      const nextScope: PluginScope = nextValue === 'personal' ? 'personal' : 'shared';
      if (mutating) return;
      if (nextScope === contextRef.current.scope && busyRef.current) return;
      epochRef.current += 1;
      const targetEpoch = epochRef.current;
      contextRef.current.scope = nextScope;
      contextRef.current.selectedDigest = '';
      setScope(nextScope);
      setSelectedDigest('');
      setGrants(new Set());
      setSelectedFile(null);
      if (fileInputRef.current) fileInputRef.current.value = '';
      resetMcpContext();

      void runOperation(
        async () => {
          await loadWorkspaceData({
            preserveMessage: false,
            scopeOverride: nextScope,
            expectedEpoch: targetEpoch,
            signal: activeAbortRef.current?.signal,
          });
        },
        { reloadAfter: false, clearMessage: false, allowConcurrentAbort: true, readOnly: true },
      );
    },
    [loadWorkspaceData, mutating, resetMcpContext, runOperation],
  );

  const handleSelectPlugin = useCallback(
    (digest: string) => {
      if (busyRef.current || digest === contextRef.current.selectedDigest) return;
      epochRef.current += 1;
      contextRef.current.selectedDigest = digest;
      setSelectedDigest(digest);
      setGrants(new Set());
      resetMcpContext();
      setError('');
    },
    [resetMcpContext],
  );

  const handleClearFilter = useCallback(() => {
    applyQueryChange('');
    filterInputRef.current?.focus?.();
  }, [applyQueryChange]);

  const handleFileChange = useCallback((event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0] || null;
    setSelectedFile(file);
  }, []);

  const handleImportSubmit = useCallback(
    (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      if (busyRef.current) return;
      const file = selectedFile || fileInputRef.current?.files?.[0] || null;
      const formData = new FormData();
      if (file) formData.set('file', file);

      void runOperation(async () => {
        if (!file || !file.size || file.size > MAX_ZIP_BYTES) {
          throw new Error('请选择不超过 10 MiB 的插件 ZIP。');
        }
        setSelectedFile(null);
        if (fileInputRef.current) fileInputRef.current.value = '';
        const value = await requestJson(
          `${sourcePrefixFor(contextRef.current.scope)}/preview`,
          'POST',
          formData,
        );
        const newDigest = typeof value.digest === 'string' ? value.digest : '';
        // Bump epoch only after preview resolves, then update context before post-op load
        contextRef.current.selectedDigest = newDigest;
        setSelectedDigest(newDigest);
        setGrants(new Set());
        resetMcpContext();
        setMessage('已安全预览，未执行任何包内脚本。');
      });
    },
    [requestJson, resetMcpContext, runOperation, selectedFile, sourcePrefixFor],
  );

  const handleRefreshRuntime = useCallback(() => {
    void runOperation(async () => {
      const result = await requestJson('/api/server/plugins/runtime/refresh', 'POST', {});
      setMessage(`当前实例：${String(result.status ?? '')}`);
    });
  }, [requestJson, runOperation]);

  const handleToggleGrant = useCallback((grant: string, checked: boolean) => {
    setGrants((prev) => {
      const next = new Set(prev);
      if (checked) next.add(grant);
      else next.delete(grant);
      return next;
    });
  }, []);

  const handleSelectAllGrants = useCallback(() => {
    setGrants(new Set(itemPermissions));
  }, [itemPermissions]);

  const handleReview = useCallback(() => {
    const digest = contextRef.current.selectedDigest;
    const sortedPermissions = [...grants].sort();
    void runOperation(async () => {
      await requestJson(`${sourcePrefixFor(contextRef.current.scope)}/${digest}/review`, 'POST', {
        permissions: sortedPermissions,
      });
      setMessage('已记录此摘要的明确权限审核。');
    });
  }, [grants, requestJson, runOperation, sourcePrefixFor]);

  const handleLifecycleAction = useCallback(
    (action: 'enable' | 'disable' | 'uninstall') => {
      const digest = contextRef.current.selectedDigest;
      void runOperation(async () => {
        const method = action === 'uninstall' ? 'DELETE' : 'POST';
        const suffix = action === 'uninstall' ? '' : `/${action}`;
        await requestJson(
          `${sourcePrefixFor(contextRef.current.scope)}/${digest}${suffix}`,
          method,
          action === 'uninstall' ? undefined : {},
        );
        setMessage(
          isServerMode
            ? '审批分发状态已保存；请空闲时应用到当前实例，查看 Host 实际就绪状态。'
            : 'Host 投影状态已更新；原生发现和会话授权单独显示。',
        );
      });
    },
    [isServerMode, requestJson, runOperation, sourcePrefixFor],
  );

  const handleConfirmUninstall = useCallback(() => {
    setUninstallConfirmOpen(false);
    handleLifecycleAction('uninstall');
  }, [handleLifecycleAction]);

  const handleMcpComponentChange = useCallback(
    (nextKey: string) => {
      if (busyRef.current) return;
      epochRef.current += 1;
      contextRef.current.mcpKey = nextKey;
      setMcpState({ ...EMPTY_MCP_STATE, mcpKey: nextKey });
      setRiskDrafts({});
      setToolSessionDrafts({});
      setEvalSessionId(null);
      setEvalConfirmed(false);
    },
    [],
  );

  const handleMcpSimpleAction = useCallback(
    (action: 'preview' | 'probe' | 'status' | 'enable' | 'disable' | 'review') => {
      void runOperation(async () => {
        if (action === 'preview') {
          const preview = (await mcpCall('preview')) as unknown as PluginMcpPreview;
          setMcpState((prev) => ({ ...prev, mcpPreview: preview }));
          setMessage('预览不执行安装。确认固定计划后再提交。');
          return;
        }
        if (action === 'status') {
          const snapshot = (await mcpCall('status')) as unknown as PluginMcpSnapshot;
          setMcpState((prev) => ({ ...prev, mcpSnapshot: snapshot }));
          return;
        }
        if (action === 'review') {
          await mcpCall('review', { expected: scopedMcp.mcpSnapshot?.fingerprint });
          setMessage('已锁定实际字节、配置与 schema。');
          return;
        }
        const result = await mcpCall(action);
        setMessage(
          result.admin_review_id
            ? `等待管理员审核：${String(result.admin_review_id)}`
            : `MCP：${String(result.status || '操作已完成，请检查 Host 状态')}`,
        );
      });
    },
    [mcpCall, runOperation, scopedMcp.mcpSnapshot],
  );

  const handleMcpInstallSubmit = useCallback(
    (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      if (busyRef.current) return;
      const preview = scopedMcp.mcpPreview;
      const envNames = asArray<string>(preview?.plan?.environment_names);
      const token = preview?.confirmation_token;
      // Read and clear secret DOM inputs synchronously before any await
      const environmentValues = readAndClearSecretFields(event.currentTarget, envNames);

      void runOperation(async () => {
        setMcpState((prev) => ({ ...prev, mcpPreview: null }));
        await mcpCall('install', {
          confirmation_token: token,
          environment_values: environmentValues,
        });
        setMessage('原生安装已完成；探测和实际 schema 审核仍待执行。');
      });
    },
    [mcpCall, runOperation, scopedMcp.mcpPreview],
  );

  const handleMcpClassify = useCallback(
    (toolName: string, fallbackTier?: string) => {
      const risk = riskDrafts[toolName] ?? fallbackTier ?? 'read_only';
      void runOperation(async () => {
        await mcpCall('classify', {
          tool_name: toolName,
          risk_tier: risk,
          allow_unattended: false,
        });
        const snapshot = (await mcpCall('status')) as unknown as PluginMcpSnapshot;
        setMcpState((prev) => ({ ...prev, mcpSnapshot: snapshot }));
      });
    },
    [mcpCall, riskDrafts, runOperation],
  );

  const handleAuthorizeToolSubmit = useCallback(
    (event: FormEvent<HTMLFormElement>, tool: PluginMcpTool) => {
      event.preventDefault();
      if (busyRef.current) return;
      const sessionId = toolSessionDrafts[tool.name] || '';
      if (!sessionId || !tool.schema_sha256 || !selectedMCP?.selection) return;
      const serverVersion = selectedMCP.selection.server_version;

      void runOperation(async () => {
        await mcpCall('authorize', {
          session_id: sessionId,
          version: serverVersion,
          tool_name: tool.name,
          schema_sha256: tool.schema_sha256,
        });
        setMessage('已由原生 MCP 授予此会话的固定工具权限。');
      });
    },
    [mcpCall, runOperation, selectedMCP, toolSessionDrafts],
  );

  const loadApprovalsInternal = useCallback(async () => {
    const session = contextRef.current.approvalSessionId;
    if (!session || !contextRef.current.sessions.some((s) => s.id === session)) {
      throw new Error('请先选择当前用户的研究会话。');
    }
    const value = await mcpCall('approvals', { session_id: session });
    if (!Array.isArray(value.items)) {
      throw new Error('待审状态响应不完整，请刷新核实。');
    }
    const nextPending = asArray<PluginMcpApproval>(value.items).filter(
      (item) => item.status === 'pending' && item.session_id === session,
    );
    if (contextRef.current.approvalSessionId === session) {
      setMcpState((prev) => ({ ...prev, mcpApprovals: nextPending }));
      contextRef.current.mcpApprovals = nextPending;
    }
    return nextPending;
  }, [mcpCall]);

  const handleApprovalSessionChange = useCallback((nextSessionId: string) => {
    if (busyRef.current) return;
    const valid = contextRef.current.sessions.some((s) => s.id === nextSessionId)
      ? nextSessionId
      : '';
    contextRef.current.approvalSessionId = valid;
    contextRef.current.mcpApprovals = [];
    setMcpState((prev) => ({ ...prev, approvalSessionId: valid, mcpApprovals: [] }));
  }, []);

  const handleRefreshApprovals = useCallback(() => {
    void runOperation(async () => {
      const pendingApprovals = await loadApprovalsInternal();
      setMessage(`待审调用：${pendingApprovals.length} 项`);
    });
  }, [loadApprovalsInternal, runOperation]);

  const handleDecideApproval = useCallback(
    (approvalId: string, approve: boolean) => {
      void runOperation(async () => {
        const curSession = contextRef.current.approvalSessionId;
        const match = contextRef.current.mcpApprovals.find(
          (item) =>
            item.id === approvalId &&
            item.session_id === curSession &&
            item.status === 'pending',
        );
        if (!match) {
          throw new Error('待审调用已变化，请先刷新状态。');
        }
        await mcpCall('decide', {
          session_id: curSession,
          approval_id: match.id,
          approve,
        });
        setMcpState((prev) => ({ ...prev, mcpApprovals: [] }));
        contextRef.current.mcpApprovals = [];
        logEvent('plugin_mcp_call_approval_decided', {
          decision: approve ? 'approved' : 'denied',
        });
        setMessage(
          approve ? '已批准本次调用；执行结果由原会话继续显示。' : '已拒绝本次调用。',
        );
        await loadApprovalsInternal();
      });
    },
    [loadApprovalsInternal, logEvent, mcpCall, runOperation],
  );

  // Personal MCP credential & fixed evaluation handlers
  const handleCredentialAction = useCallback(
    (action: 'credential-status' | 'credential-delete') => {
      const supportInfo = selectedMCP?.credential_support;
      void runOperation(async () => {
        if (!supportInfo) {
          throw new Error('此组件不支持个人静态凭据。');
        }
        const result = (await mcpCall(action, {
          resource: supportInfo.resource,
          slot: supportInfo.slot,
        })) as unknown as PluginMcpCredentialStatus;
        setMcpState((prev) => ({ ...prev, mcpCredential: result }));
      });
    },
    [mcpCall, runOperation, selectedMCP],
  );

  const handleCredentialSaveSubmit = useCallback(
    (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      if (busyRef.current) return;
      const supportInfo = selectedMCP?.credential_support;
      // Read and synchronously wipe password DOM field before awaiting
      const values = readAndClearSecretFields(event.currentTarget, ['token']);
      let bearer: string | null = values.token || '';

      void runOperation(async () => {
        if (!supportInfo || !bearer) {
          bearer = null;
          throw new Error('请填写当前组件的新凭据。');
        }
        try {
          const result = (await mcpCall('credential-save', {
            resource: supportInfo.resource,
            slot: supportInfo.slot,
            token: bearer,
          })) as unknown as PluginMcpCredentialStatus;
          setMcpState((prev) => ({ ...prev, mcpCredential: result }));
        } finally {
          bearer = null;
        }
        setMessage('个人凭据已保存；尚未启动查询。');
      });
    },
    [mcpCall, runOperation, selectedMCP],
  );

  const handleEvaluationPreviewSubmit = useCallback(
    (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      if (busyRef.current) return;
      const cutoff = scopedMcp.mcpEvaluationCutoff;
      void runOperation(async () => {
        const preview = (await mcpCall('evaluation-preview', {
          cutoff,
        })) as unknown as PluginMcpEvaluationPreview;
        setMcpState((prev) => ({
          ...prev,
          mcpEvaluationPreview: preview,
          mcpBudget: null,
        }));
        setEvalConfirmed(false);
        setMessage('仅生成固定清单，没有发起查询或授权费用。');
      });
    },
    [mcpCall, runOperation, scopedMcp.mcpEvaluationCutoff],
  );

  const handleEvaluationAuthorizeSubmit = useCallback(
    (event: FormEvent<HTMLFormElement>) => {
      event.preventDefault();
      if (busyRef.current) return;
      const preview = scopedMcp.mcpEvaluationPreview;
      const targetSession = evalSessionId !== null ? evalSessionId : scopedMcp.approvalSessionId;
      const confirmed = evalConfirmed;
      const serverVersion = selectedMCP?.selection?.server_version;

      void runOperation(async () => {
        if (
          !preview ||
          !confirmed ||
          !contextRef.current.sessions.some((s) => s.id === targetSession)
        ) {
          throw new Error('请确认固定清单、费用上限及当前账户会话。');
        }
        const budget = (await mcpCall('evaluation-authorize', {
          session_id: targetSession,
          version: serverVersion,
          entries: preview.entries,
          catalog_sha256: preview.catalog_sha256,
          max_credits: preview.max_credits,
          confirmed: true,
        })) as unknown as PluginMcpBudget;
        setMcpState((prev) => ({ ...prev, mcpBudget: budget }));
        setMessage('已记录固定清单授权，尚未执行收费调用。');
      });
    },
    [evalConfirmed, evalSessionId, mcpCall, runOperation, scopedMcp, selectedMCP],
  );

  const handleEvaluationCall = useCallback(
    (entryId: string) => {
      const budget = scopedMcp.mcpBudget;
      const preview = scopedMcp.mcpEvaluationPreview;
      void runOperation(async () => {
        if (
          !budget ||
          !asArray<PluginMcpEvaluationEntry>(preview?.entries).some(
            (entry) => `${entry.subject}:${entry.query}` === entryId,
          )
        ) {
          throw new Error('请先检查并授权当前清单。');
        }
        const result = (await mcpCall('evaluation-call', {
          session_id: budget.session_id,
          budget_id: budget.id,
          entry_id: entryId,
        })) as {
          cost?: { status?: string };
          status?: string;
          evidence?: { dataset_id?: string };
        };
        setMessage(
          `调用状态：${result.cost?.status || result.status || ''}；已冻结为待核验线索 ${result.evidence?.dataset_id || ''}。`,
        );
      });
    },
    [mcpCall, runOperation, scopedMcp.mcpBudget, scopedMcp.mcpEvaluationPreview],
  );

  const handleApproveNativeReview = useCallback(
    (reviewId: string) => {
      void runOperation(async () => {
        await requestJson(`/api/server/plugins/reviews/${reviewId}/approve`, 'POST', {});
        setMessage('已批准该用户、安装与工具的固定快照。');
      });
    },
    [requestJson, runOperation],
  );

  const pendingSessionApprovals = useMemo(
    () =>
      scopedMcp.mcpApprovals.filter(
        (item) =>
          item.status === 'pending' && item.session_id === scopedMcp.approvalSessionId,
      ),
    [scopedMcp.approvalSessionId, scopedMcp.mcpApprovals],
  );

  // Initial loading state: mutually exclusive skeleton (no flash on subsequent refreshes)
  if (!hasLoadedOnce && busy) {
    return (
      <section
        className="plugin-workspace rwb-sp-plugins rwb-settings-stack"
        data-plugin-workspace=""
        data-rwb-react-plugins="true"
        aria-label="插件管理"
        aria-busy="true"
      >
        <StateView variant="loading" layout="split" title="正在读取插件与沙箱状态…" />
      </section>
    );
  }

  // Initial load failed before any items loaded
  if (!hasLoadedOnce && error) {
    return (
      <section
        className="plugin-workspace rwb-sp-plugins rwb-settings-stack"
        data-plugin-workspace=""
        data-rwb-react-plugins="true"
        aria-label="插件管理"
        aria-busy={busy}
      >
        <StateView
          variant="error"
          title="读取插件与沙箱状态失败"
          action={
            <Button variant="primary" size="sm" onClick={handleReload} disabled={busy}>
              重试
            </Button>
          }
        >
          {error}
        </StateView>
      </section>
    );
  }

  return (
    <section
      className="plugin-workspace rwb-sp-plugins rwb-settings-stack"
      data-plugin-workspace=""
      data-rwb-react-plugins="true"
      aria-label="插件管理"
      aria-busy={busy}
    >
      {/* Group 1: Import & Scope Sync */}
      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <h2 className="rwb-sp-group-title">扩展包导入与同步</h2>
          <RefreshButton
            label="刷新状态"
            loadingLabel="刷新中…"
            size="sm"
            loading={busy}
            disabled={busy}
            data-plugin-action="reload"
            aria-label="刷新状态"
            onClick={handleReload}
          />
        </div>
        <div className="rwb-sp-card">
          {isServerMode ? (
            <div className="rwb-sp-row rwb-sp-plugin-row">
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-title">审批范围</span>
                <span className="rwb-sp-row-desc">
                  管理员共享对所有用户生效；个人范围仅对当前账号生效。
                </span>
              </div>
              <div className="rwb-sp-row-control">
                <div data-plugin-scope-group="">
                  <SegmentedControl
                    label="审批范围"
                    hideLegend
                    size="sm"
                    options={SCOPE_OPTIONS}
                    value={scope}
                    disabled={mutating}
                    onChange={handleScopeChange}
                  />
                </div>
                <Button
                  variant="secondary"
                  size="sm"
                  data-plugin-action="refresh-runtime"
                  disabled={busy}
                  onClick={handleRefreshRuntime}
                >
                  应用到当前实例
                </Button>
              </div>
            </div>
          ) : null}

          {isAdmin ? (
            <form
              data-plugin-import=""
              className="rwb-sp-row rwb-sp-plugin-row plugin-import"
              onSubmit={handleImportSubmit}
            >
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-title">导入固定版本插件 ZIP</span>
                <span className="rwb-sp-row-desc">
                  {selectedFile ? (
                    <span className="rwb-sp-file-chip">{selectedFile.name}</span>
                  ) : (
                    '仅做离线拆包与权限指纹预览，不执行包内任何脚本。'
                  )}
                </span>
              </div>
              <div className="rwb-sp-row-control">
                <label className="rwb-sp-file-trigger">
                  <ShellIcon name="upload" className="ui-icon" />
                  <span>{selectedFile ? '重新选择' : '选择 ZIP'}</span>
                  <input
                    ref={fileInputRef}
                    name="file"
                    type="file"
                    accept=".zip,application/zip"
                    disabled={busy}
                    onChange={handleFileChange}
                  />
                </label>
                <Button variant="primary" size="sm" type="submit" disabled={busy}>
                  安全预览
                </Button>
              </div>
            </form>
          ) : (
            <div className="rwb-sp-row rwb-sp-plugin-row">
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-desc">
                  仅管理员可导入、审核和分发插件。你可以查看支持状态，并为已批准的 MCP
                  配置自己的凭据与会话授权。
                </span>
              </div>
            </div>
          )}

          <div data-plugin-section="status" className="rwb-sp-plugin-status-region">
            {message ? (
              <StatusBanner tone={resolveMessageTone(message)} onDismiss={() => setMessage('')}>
                {message}
              </StatusBanner>
            ) : (
              <p role="status" aria-live="polite" className="rwb-sr-only" />
            )}
            {error ? (
              <StatusBanner tone="danger" onDismiss={() => setError('')}>
                {error}
              </StatusBanner>
            ) : null}
          </div>
        </div>
      </div>

      {/* Outside-Inventory Search / Tool Filter Bar */}
      {showFilter ? (
        <div className="rwb-sp-plugin-filter-bar" data-plugin-section="filter">
          <div className="rwb-sp-ds-search">
            <input
              ref={filterInputRef}
              type="search"
              data-plugin-filter=""
              value={pluginQuery}
              placeholder="搜索已导入插件、组件或工具…"
              aria-label="搜索插件或工具"
              disabled={busy}
              onChange={(event) => applyQueryChange(event.target.value)}
            />
            {query ? (
              <button
                type="button"
                className="rwb-sp-ds-search-clear"
                data-plugin-action="clear-filter"
                aria-label="清空插件搜索"
                disabled={busy}
                onClick={handleClearFilter}
              >
                <ShellIcon name="close" className="ui-icon" />
              </button>
            ) : null}
          </div>
        </div>
      ) : null}

      {/* Group 2: Imported Plugin Inventory & Detail */}
      <div className="rwb-sp-group" data-plugin-section="inventory">
        <div className="rwb-sp-group-header">
          <h2 className="rwb-sp-group-title">
            已导入扩展包
            {items.length > 0 ? (
              <span className="rwb-sp-group-count">
                {query ? `${filteredItems.length}/${items.length}` : items.length}
              </span>
            ) : null}
          </h2>
        </div>

        <div className="rwb-sp-card rwb-sp-plugin-inventory-card">
          {items.length > 0 && filteredItems.length === 0 ? (
            <div className="rwb-sp-plugin-empty-state is-borderless">
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-title">
                  {`未找到匹配「${pluginQuery.trim()}」的插件或工具`}
                </span>
                <span className="rwb-sp-row-desc">
                  可更换关键词或清空搜索条件查看全部已导入扩展包。
                </span>
              </div>
              <Button
                variant="secondary"
                size="sm"
                data-plugin-action="clear-filter"
                disabled={busy}
                onClick={handleClearFilter}
              >
                清空搜索
              </Button>
            </div>
          ) : items.length === 0 ? (
            <div className="rwb-sp-plugin-empty-state is-borderless">
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-title">尚未导入扩展包</span>
                <span className="rwb-sp-row-desc">
                  导入固定版本 ZIP 后，可逐项查看权限、SHA-256 指纹与组件支持状态。
                </span>
              </div>
            </div>
          ) : (
            <div className="plugin-layout">
              <nav aria-label="插件版本" className="plugin-versions">
                {filteredItems.map((row) => {
                  const badge = resolveVersionBadge(row, isServerMode);
                  const isCurrent = row.digest === displayedItem?.digest;
                  return (
                    <button
                      key={row.digest}
                      type="button"
                      className={`plugin-version${isCurrent ? ' selected' : ''}`}
                      data-plugin-select={row.digest}
                      aria-current={isCurrent ? 'true' : undefined}
                      disabled={busy}
                      onClick={() => handleSelectPlugin(row.digest)}
                    >
                      <strong className="rwb-ellipsis" data-tooltip={row.name}>
                        {row.name}
                      </strong>
                      <span className="rwb-sp-plugin-version-meta">
                        <span>v{row.version}</span>
                        <Badge tone={badge.tone} size="sm">
                          {badge.label}
                        </Badge>
                      </span>
                      <small className="rwb-sp-plugin-version-digest">
                        {row.digest.slice(0, 16)}
                      </small>
                    </button>
                  );
                })}
              </nav>

              <div className="plugin-detail">
                {displayedItem ? (
                  <>
                    <div className="rwb-sp-plugin-detail-head">
                      <div className="rwb-sp-plugin-detail-title-row">
                        <h3>
                          {displayedItem.name}{' '}
                          <span className="rwb-sp-plugin-ver-muted">v{displayedItem.version}</span>
                        </h3>
                        {(() => {
                          const badge = resolveVersionBadge(displayedItem, isServerMode);
                          return (
                            <Badge tone={badge.tone} size="sm">
                              {badge.label}
                            </Badge>
                          );
                        })()}
                      </div>
                      <div className="plugin-digest">
                        <span>SHA-256</span>
                        <CopyableCode
                          value={displayedItem.digest}
                          label="复制 SHA-256 摘要"
                          toastMessage="已复制 SHA-256 摘要"
                        />
                      </div>
                      <p className="rwb-sp-row-desc">
                        {runtimeItem
                          ? '以下就绪状态来自当前 Host。'
                          : isServerMode
                            ? '此版本是审批仓记录，尚未在当前 Host 发现。'
                            : '发布投影与 DSH 发现分开记录；下一次研究会话会核对原生加载。'}
                      </p>
                    </div>

                    {/* Component Support Table */}
                    <div className="rwb-sp-plugin-table-wrap">
                      <table className="plugin-components">
                        <thead>
                          <tr>
                            <th>组件</th>
                            <th>兼容程度</th>
                            <th>当前执行状态</th>
                          </tr>
                        </thead>
                        <tbody>
                          {asArray<PluginComponent>(projected?.components).map((component) => {
                            const supportLabel =
                              (component.support && PLUGIN_SUPPORT_LABELS[component.support]) ||
                              '未知';
                            const reasonText = component.ready
                              ? 'Host 已加载并授权'
                              : (component.reason && PLUGIN_REASON_LABELS[component.reason]) ||
                                component.reason ||
                                '尚未就绪';
                            return (
                              <tr key={`${component.kind}:${component.key}`}>
                                <td>
                                  <code>
                                    {component.kind} / {component.key}
                                  </code>
                                </td>
                                <td>
                                  <Badge tone={resolveSupportTone(component.support)} size="sm">
                                    {supportLabel}
                                  </Badge>
                                </td>
                                <td>
                                  <span data-plugin-reason={component.reason || ''}>
                                    {reasonText}
                                  </span>
                                  {component.issues && component.issues.length > 0 ? (
                                    <ul className="rwb-sp-plugin-issues">
                                      {component.issues.map((issue, idx) => (
                                        <li key={`${issue.code}-${idx}`}>
                                          {issue.code}：{issue.message}
                                        </li>
                                      ))}
                                    </ul>
                                  ) : null}
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>

                    {/* Raw File Inventory */}
                    <details className="rwb-sp-plugin-inspect">
                      <summary>
                        检查原始文件与内容摘要（
                        {asArray<PluginFileEntry>(displayedItem.file_inventory).length} 个）
                      </summary>
                      <ul className="plugin-files">
                        {asArray<PluginFileEntry>(displayedItem.file_inventory).map((file) => {
                          const safePath = String(file.path || '')
                            .split('/')
                            .map(encodeURIComponent)
                            .join('/');
                          const href = withBase(
                            `${currentSourcePrefix}/${displayedItem.digest}/files/${safePath}`,
                          );
                          return (
                            <li key={`${file.path}-${file.sha256}`}>
                              <a href={href} download>
                                {file.path}
                              </a>{' '}
                              · {String(file.bytes ?? '')} B <code>{file.sha256}</code>
                            </li>
                          );
                        })}
                      </ul>
                    </details>

                    {/* Admin Permissions & Lifecycle */}
                    {isAdmin ? (
                      <>
                        <section
                          className="rwb-sp-plugin-section rwb-sp-plugin-grants"
                          aria-label="本版本请求的权限"
                        >
                          <h4>本版本请求的权限</h4>
                          {itemPermissions.length > 0 ? (
                            <div className="rwb-sp-plugin-grant-list">
                              {itemPermissions.map((grant, index) => (
                                <label key={grant} className="plugin-grant">
                                  <input
                                    type="checkbox"
                                    data-plugin-grant={String(index)}
                                    checked={activeGrants.has(grant)}
                                    disabled={busy}
                                    onChange={(event) =>
                                      handleToggleGrant(grant, event.target.checked)
                                    }
                                  />
                                  <code>{grant}</code>
                                </label>
                              ))}
                            </div>
                          ) : (
                            <p className="rwb-sp-row-desc">此包没有可执行组件权限。</p>
                          )}
                          <div className="button-row">
                            <Button
                              variant="secondary"
                              size="sm"
                              data-plugin-action="select-grants"
                              disabled={busy}
                              onClick={handleSelectAllGrants}
                            >
                              选择本版本全部权限
                            </Button>
                            <Button
                              variant="primary"
                              size="sm"
                              data-plugin-action="review"
                              disabled={busy || !allGranted}
                              onClick={handleReview}
                            >
                              审核并授权所选权限
                            </Button>
                          </div>
                          <p className="rwb-sp-row-desc">
                            授权绑定本包摘要与全部权限。版本、脚本、依赖或新权限变化需要重新审核；安装不会运行包内安装脚本。
                          </p>
                        </section>

                        <div className="button-row rwb-sp-plugin-lifecycle-row">
                          <Button
                            variant="primary"
                            size="sm"
                            data-plugin-action="enable"
                            disabled={busy || !displayedItem.review}
                            onClick={() => handleLifecycleAction('enable')}
                          >
                            {hasOtherEnabledVersion ? '回滚到此已审版本' : '启用此已审版本'}
                          </Button>
                          <Button
                            variant="secondary"
                            size="sm"
                            data-plugin-action="disable"
                            disabled={
                              busy ||
                              !(displayedItem.approved_for_sessions || displayedItem.enabled)
                            }
                            onClick={() => handleLifecycleAction('disable')}
                          >
                            撤权并停用
                          </Button>
                          <Button
                            variant="danger"
                            size="sm"
                            data-plugin-action="uninstall"
                            disabled={busy}
                            onClick={() => setUninstallConfirmOpen(true)}
                          >
                            卸载本版本
                          </Button>
                        </div>
                      </>
                    ) : null}

                    {/* MCP Component Controls */}
                    {mcpComponents.length > 0 && selectedMCP ? (
                      <section className="rwb-sp-plugin-section" data-plugin-section="mcp">
                        <div className="rwb-sp-plugin-section-head">
                          <h3>此插件的 MCP</h3>
                          <div className="rwb-sp-plugin-inline-control">
                            <span className="rwb-sp-row-desc">组件</span>
                            <TightSelect
                              label="选择 MCP 组件"
                              value={selectedMCP.key}
                              options={mcpComponentOptions}
                              disabled={busy}
                              selectDataAttr={{ 'data-plugin-mcp': '' }}
                              onChange={handleMcpComponentChange}
                            />
                          </div>
                        </div>

                        <p className="rwb-sp-row-desc">
                          包审批、原生安装确认、实际字节/schema
                          审批、启用和会话授权各自保留。macOS 受管本地 MCP 仅开放离线
                          Python，安装包只读、独立临时目录可写，禁止网络、子进程与供应商凭据；其他本地运行方式保持停用。固定远程端点保留原审核流程。服务器
                          OAuth 回调尚未适配；需要 OAuth 的连接保持未就绪。
                        </p>

                        <div className="button-row">
                          <Button
                            variant="secondary"
                            size="sm"
                            data-plugin-action="mcp-preview"
                            disabled={busy || localMCPBlocked || !displayedItem.review}
                            onClick={() => handleMcpSimpleAction('preview')}
                          >
                            生成原生安装预览
                          </Button>
                          <Button
                            variant="secondary"
                            size="sm"
                            data-plugin-action="mcp-probe"
                            disabled={busy || localMCPBlocked}
                            onClick={() => handleMcpSimpleAction('probe')}
                          >
                            探测已安装组件
                          </Button>
                          <Button
                            variant="secondary"
                            size="sm"
                            data-plugin-action="mcp-status"
                            disabled={busy}
                            onClick={() => handleMcpSimpleAction('status')}
                          >
                            查看当前工具与审批快照
                          </Button>
                          <Button
                            variant="secondary"
                            size="sm"
                            data-plugin-action="mcp-enable"
                            disabled={busy || localMCPBlocked}
                            onClick={() => handleMcpSimpleAction('enable')}
                          >
                            空闲时启用 MCP
                          </Button>
                          <Button
                            variant="danger"
                            size="sm"
                            data-plugin-action="mcp-disable"
                            disabled={busy}
                            onClick={() => handleMcpSimpleAction('disable')}
                          >
                            停用 MCP
                          </Button>
                        </div>

                        {/* Fixed Native Install Confirmation Form */}
                        {scopedMcp.mcpPreview && !localMCPBlocked ? (
                          <form
                            data-plugin-mcp-install=""
                            className="rwb-sp-plugin-subform"
                            onSubmit={handleMcpInstallSubmit}
                          >
                            <h4>确认此固定安装计划</h4>
                            <details className="rwb-sp-plugin-inspect">
                              <summary>查看固定安装计划</summary>
                              <pre className="rwb-sp-plugin-pre">
                                {JSON.stringify(scopedMcp.mcpPreview.plan, null, 2)}
                              </pre>
                            </details>
                            {asArray<string>(scopedMcp.mcpPreview.plan?.environment_names).map(
                              (envName) => (
                                <label key={envName} className="rwb-sp-plugin-field-label">
                                  <span>{envName}</span>
                                  <SecretInput
                                    name={envName}
                                    autoComplete="off"
                                    required
                                    disabled={busy}
                                  />
                                </label>
                              ),
                            )}
                            <div className="button-row">
                              <Button variant="primary" size="sm" type="submit" disabled={busy}>
                                确认原生安装
                              </Button>
                            </div>
                          </form>
                        ) : null}

                        {/* Installed Snapshot & Tool List */}
                        {scopedMcp.mcpSnapshot ? (
                          <div className="rwb-sp-plugin-snapshot">
                            <h4>实际安装与工具快照</h4>
                            <details className="rwb-sp-plugin-inspect">
                              <summary>查看安装指纹与 schema</summary>
                              <pre className="rwb-sp-plugin-pre">
                                {JSON.stringify(scopedMcp.mcpSnapshot.fingerprint, null, 2)}
                              </pre>
                            </details>
                            {!isServerMode && isAdmin ? (
                              <div className="button-row">
                                <Button
                                  variant="primary"
                                  size="sm"
                                  data-plugin-action="mcp-review"
                                  disabled={busy}
                                  onClick={() => handleMcpSimpleAction('review')}
                                >
                                  审核并锁定这份工具 schema
                                </Button>
                              </div>
                            ) : null}
                            <div className="rwb-sp-plugin-tool-list">
                              {activeFilteredTools.length > 0 ? (
                                activeFilteredTools.map((tool) => (
                                  <div
                                    key={tool.name}
                                    className="rwb-sp-plugin-tool-row plugin-tool"
                                  >
                                    <div className="rwb-sp-plugin-tool-head">
                                      <strong>{tool.name}</strong>
                                      <code className="rwb-sp-plugin-tool-schema">
                                        {tool.schema_sha256 || 'schema 尚未登记'}
                                      </code>
                                    </div>
                                    {tool.description ? (
                                      <p className="rwb-sp-row-desc">{tool.description}</p>
                                    ) : null}
                                    {isAdmin ? (
                                      <div className="rwb-sp-plugin-inline-form">
                                        <span className="rwb-sp-row-desc">人工风险分类</span>
                                        <TightSelect
                                          label={`人工风险分类 ${tool.name}`}
                                          value={
                                            riskDrafts[tool.name] ?? tool.risk_tier ?? 'read_only'
                                          }
                                          options={RISK_TIER_OPTIONS}
                                          disabled={busy}
                                          selectDataAttr={{ 'data-plugin-risk': tool.name }}
                                          onChange={(val) =>
                                            setRiskDrafts((prev) => ({ ...prev, [tool.name]: val }))
                                          }
                                        />
                                        <Button
                                          variant="secondary"
                                          size="sm"
                                          data-plugin-action="mcp-classify"
                                          data-tool={tool.name}
                                          disabled={busy}
                                          onClick={() =>
                                            handleMcpClassify(tool.name, tool.risk_tier)
                                          }
                                        >
                                          保存此工具风险分类
                                        </Button>
                                      </div>
                                    ) : null}
                                    <form
                                      data-plugin-authorize=""
                                      data-tool={tool.name}
                                      className="rwb-sp-plugin-inline-form"
                                      onSubmit={(event) => handleAuthorizeToolSubmit(event, tool)}
                                    >
                                      <span className="rwb-sp-row-desc">授权到已有会话</span>
                                      <TightSelect
                                        label={`授权到已有会话 ${tool.name}`}
                                        name="session_id"
                                        value={toolSessionDrafts[tool.name] || ''}
                                        options={sessionOptions}
                                        disabled={busy}
                                        onChange={(val) =>
                                          setToolSessionDrafts((prev) => ({
                                            ...prev,
                                            [tool.name]: val,
                                          }))
                                        }
                                      />
                                      <Button
                                        variant="secondary"
                                        size="sm"
                                        type="submit"
                                        disabled={
                                          busy ||
                                          !tool.schema_sha256 ||
                                          !toolSessionDrafts[tool.name]
                                        }
                                      >
                                        授予这个会话的固定工具权限
                                      </Button>
                                    </form>
                                  </div>
                                ))
                              ) : activeTools.length > 0 ? (
                                <p className="rwb-sp-row-desc">当前筛选下没有匹配的工具。</p>
                              ) : null}
                            </div>
                          </div>
                        ) : null}
                      </section>
                    ) : null}

                    {/* Personal MCP Credentials & Fixed Sample Evaluation */}
                    {selectedMCP?.credential_support ? (
                      <section
                        className="rwb-sp-plugin-section"
                        aria-label="个人数据连接"
                        data-plugin-section="credentials"
                      >
                        <h4>小创个人数据连接</h4>
                        <p className="rwb-sp-row-desc">
                          凭据仅存于当前账户的系统凭据库；不会回显。此连接尚未通过内容准入，返回内容作为待核验线索。研究与收费调用默认关闭。
                        </p>
                        <div className="rwb-sp-plugin-inline-form">
                          <Button
                            variant="secondary"
                            size="sm"
                            data-plugin-action="mcp-credential-status"
                            disabled={busy}
                            onClick={() => handleCredentialAction('credential-status')}
                          >
                            读取凭据状态
                          </Button>
                          <span role="status" className="rwb-sp-plugin-cred-status">
                            <Badge
                              tone={
                                scopedMcp.mcpCredential?.configured === true
                                  ? 'success'
                                  : scopedMcp.mcpCredential?.configured === false
                                    ? 'warning'
                                    : 'neutral'
                              }
                              size="sm"
                            >
                              {scopedMcp.mcpCredential?.configured === true
                                ? '已配置'
                                : scopedMcp.mcpCredential?.configured === false
                                  ? '未配置'
                                  : '尚未读取凭据状态'}
                            </Badge>
                          </span>
                          <Button
                            variant="danger"
                            size="sm"
                            data-plugin-action="mcp-credential-delete"
                            disabled={busy}
                            onClick={() => handleCredentialAction('credential-delete')}
                          >
                            删除个人凭据
                          </Button>
                        </div>

                        <form
                          data-plugin-credential=""
                          className="rwb-sp-plugin-inline-form"
                          onSubmit={handleCredentialSaveSubmit}
                        >
                          <label className="rwb-sp-plugin-field-label">
                            <span>新的访问令牌</span>
                            <SecretInput
                              name="token"
                              autoComplete="new-password"
                              required
                              disabled={busy}
                            />
                          </label>
                          <Button variant="primary" size="sm" type="submit" disabled={busy}>
                            保存个人凭据
                          </Button>
                        </form>

                        <div className="rwb-sp-plugin-section">
                          <h4>固定样本评估</h4>
                          <p className="rwb-sp-row-desc">
                            贵州茅台、宁德时代、中芯国际；产业链、机构调研、一致预期、预测调整、预告超预期、风险标签。18
                            次调用，最高 54 子弹。产业链仅代表当前关系，不能冒充历史数据。
                          </p>
                          <form
                            data-plugin-evaluation-preview=""
                            className="rwb-sp-plugin-inline-form"
                            onSubmit={handleEvaluationPreviewSubmit}
                          >
                            <label className="rwb-sp-plugin-field-label">
                              <span>评估截止日期</span>
                              <input
                                type="date"
                                name="cutoff"
                                className="rwb-sp-plugin-date-input"
                                value={scopedMcp.mcpEvaluationCutoff}
                                required
                                disabled={busy}
                                onChange={(event) =>
                                  setMcpState((prev) => ({
                                    ...prev,
                                    mcpEvaluationCutoff: event.target.value,
                                  }))
                                }
                              />
                            </label>
                            <Button variant="secondary" size="sm" type="submit" disabled={busy}>
                              生成固定调用清单
                            </Button>
                          </form>

                          {scopedMcp.mcpCandidate ? (
                            <p className="rwb-sp-row-desc">
                              {scopedMcp.mcpCandidate.status} · 正式报告准入：未通过
                            </p>
                          ) : null}

                          {scopedMcp.mcpEvaluationPreview ? (
                            <div className="rwb-sp-plugin-eval-preview">
                              <p className="rwb-sp-row-title">
                                清单 {scopedMcp.mcpEvaluationPreview.cutoff} ·{' '}
                                {scopedMcp.mcpEvaluationPreview.calls} 次 · 最高{' '}
                                {scopedMcp.mcpEvaluationPreview.max_credits} 子弹
                              </p>
                              <div className="rwb-sp-plugin-table-wrap">
                                <table className="plugin-components">
                                  <thead>
                                    <tr>
                                      <th>标的</th>
                                      <th>查询</th>
                                      <th>固定参数</th>
                                      <th className="is-num">上限</th>
                                      <th>执行</th>
                                    </tr>
                                  </thead>
                                  <tbody>
                                    {asArray<PluginMcpEvaluationEntry>(
                                      scopedMcp.mcpEvaluationPreview.entries,
                                    ).map((entry) => {
                                      const entryKey = `${entry.subject}:${entry.query}`;
                                      return (
                                        <tr key={entryKey}>
                                          <td>{entry.subject}</td>
                                          <td>
                                            <div>{entry.query}</div>
                                            <code>{entry.tool_name}</code>
                                          </td>
                                          <td>
                                            <code>{JSON.stringify(entry.arguments)}</code>
                                          </td>
                                          <td className="is-num">{entry.credits}</td>
                                          <td>
                                            {scopedMcp.mcpBudget ? (
                                              <Button
                                                variant="secondary"
                                                size="sm"
                                                data-plugin-action="mcp-evaluation-call"
                                                data-entry={entryKey}
                                                disabled={busy}
                                                onClick={() => handleEvaluationCall(entryKey)}
                                              >
                                                执行此查询
                                              </Button>
                                            ) : (
                                              <span className="rwb-sp-row-desc">需先明确授权</span>
                                            )}
                                          </td>
                                        </tr>
                                      );
                                    })}
                                  </tbody>
                                </table>
                              </div>
                              <p className="rwb-sp-row-desc">
                                工具与参数已绑定当前审批的
                                schema。授权不会执行调用；真实评估须再显式启动，不能自动重试未知结果。
                              </p>
                              <form
                                data-plugin-evaluation-authorize=""
                                className="rwb-sp-plugin-subform"
                                onSubmit={handleEvaluationAuthorizeSubmit}
                              >
                                <div className="rwb-sp-plugin-inline-form">
                                  <span className="rwb-sp-row-desc">授权会话</span>
                                  <TightSelect
                                    label="授权会话"
                                    name="session_id"
                                    value={
                                      evalSessionId !== null
                                        ? evalSessionId
                                        : scopedMcp.approvalSessionId
                                    }
                                    options={sessionOptions}
                                    disabled={busy}
                                    onChange={(val) => setEvalSessionId(val)}
                                  />
                                </div>
                                <label className="plugin-grant">
                                  <input
                                    type="checkbox"
                                    name="confirmed"
                                    checked={evalConfirmed}
                                    required
                                    disabled={busy}
                                    onChange={(event) => setEvalConfirmed(event.target.checked)}
                                  />
                                  <span>
                                    我授权此清单最多 {scopedMcp.mcpEvaluationPreview.max_credits}{' '}
                                    子弹；未知受理继续占用额度，取消不推定退款。
                                  </span>
                                </label>
                                <div className="button-row">
                                  <Button variant="primary" size="sm" type="submit" disabled={busy}>
                                    授权这份固定清单
                                  </Button>
                                </div>
                              </form>
                            </div>
                          ) : null}

                          {scopedMcp.mcpBudget ? (
                            <p role="status" className="rwb-sp-row-desc">
                              固定预算已记录；每次点击仅执行清单中的一项，重复点击只恢复原调用。授权编号{' '}
                              <code>{scopedMcp.mcpBudget.id}</code>
                            </p>
                          ) : null}
                        </div>
                      </section>
                    ) : null}

                    {/* Pending Tool Call Approvals */}
                    {mcpComponents.length > 0 ? (
                      <section
                        className="rwb-sp-plugin-section plugin-call-approvals"
                        data-plugin-section="call-approvals"
                      >
                        <h4>待审工具调用</h4>
                        <div className="rwb-sp-plugin-inline-form">
                          <span className="rwb-sp-row-desc">待审批会话</span>
                          <TightSelect
                            label="待审批会话"
                            value={scopedMcp.approvalSessionId}
                            options={sessionOptions}
                            disabled={busy}
                            selectDataAttr={{ 'data-plugin-approval-session': '' }}
                            onChange={handleApprovalSessionChange}
                          />
                          <Button
                            variant="secondary"
                            size="sm"
                            data-plugin-action="mcp-approvals"
                            disabled={busy || !scopedMcp.approvalSessionId}
                            onClick={handleRefreshApprovals}
                          >
                            刷新待审调用
                          </Button>
                        </div>
                        <p className="rwb-sp-row-desc">
                          批准仅适用于本次调用、所选会话及已锁定的工具和输入摘要；参数正文不会在此显示。
                        </p>
                        {pendingSessionApprovals.length > 0 ? (
                          <div className="rwb-sp-plugin-tool-list">
                            {pendingSessionApprovals.map((approval) => (
                              <div
                                key={approval.id}
                                className="rwb-sp-plugin-tool-row plugin-tool"
                              >
                                <div className="rwb-sp-plugin-tool-head">
                                  <strong>{approval.tool_name}</strong>
                                  <small className="rwb-sp-row-desc">v{approval.version}</small>
                                </div>
                                <div className="button-row">
                                  <Button
                                    variant="danger"
                                    size="sm"
                                    data-plugin-action="mcp-call-deny"
                                    data-approval={approval.id}
                                    disabled={busy}
                                    onClick={() => handleDecideApproval(approval.id, false)}
                                  >
                                    拒绝本次调用
                                  </Button>
                                  <Button
                                    variant="primary"
                                    size="sm"
                                    data-plugin-action="mcp-call-approve"
                                    data-approval={approval.id}
                                    disabled={busy}
                                    onClick={() => handleDecideApproval(approval.id, true)}
                                  >
                                    批准本次调用
                                  </Button>
                                </div>
                              </div>
                            ))}
                          </div>
                        ) : scopedMcp.approvalSessionId ? (
                          <p className="rwb-sp-row-desc">当前会话没有待审调用。</p>
                        ) : null}
                      </section>
                    ) : null}
                  </>
                ) : null}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Group 3: Server Admin Pending Personal MCP Native Snapshot Queue */}
      {isServerMode && isAdmin ? (
        <div className="rwb-sp-group" data-plugin-section="pending">
          <div className="rwb-sp-group-header">
            <h2 className="rwb-sp-group-title">
              待审的个人 MCP 实际快照
              {pending.length > 0 ? (
                <span className="rwb-sp-group-count">{pending.length}</span>
              ) : null}
            </h2>
          </div>
          <div className="rwb-sp-card">
            {pending.length > 0 ? (
              pending.map((review) => (
                <div
                  key={review.id}
                  className="rwb-sp-row rwb-sp-plugin-row rwb-sp-row-stacked"
                >
                  <div className="rwb-sp-row-top">
                    <div className="rwb-sp-row-copy">
                      <span className="rwb-sp-row-title">
                        用户 {review.owner} · {review.component}
                      </span>
                    </div>
                    <div className="rwb-sp-row-control">
                      <Button
                        variant="primary"
                        size="sm"
                        data-plugin-action="approve-native"
                        data-review={review.id}
                        disabled={busy}
                        onClick={() => handleApproveNativeReview(review.id)}
                      >
                        批准这份固定快照
                      </Button>
                    </div>
                  </div>
                  <details className="rwb-sp-plugin-inspect">
                    <summary>查看个人 MCP 快照</summary>
                    <pre className="rwb-sp-plugin-pre">
                      {JSON.stringify(review.snapshot, null, 2)}
                    </pre>
                  </details>
                </div>
              ))
            ) : (
              <div className="rwb-sp-plugin-empty-state is-borderless">
                <div className="rwb-sp-row-copy">
                  <span className="rwb-sp-row-title">暂无待审快照</span>
                  <span className="rwb-sp-row-desc">
                    用户探测组件后，由服务器生成锁定用户和安装的待审记录。
                  </span>
                </div>
              </div>
            )}
          </div>
        </div>
      ) : null}

      {/* Uninstall Confirmation GlassModal */}
      <GlassModal
        open={uninstallConfirmOpen}
        size="sm"
        title="卸载扩展包版本"
        onClose={() => setUninstallConfirmOpen(false)}
        footer={
          <div className="button-row">
            <Button
              variant="secondary"
              size="sm"
              onClick={() => setUninstallConfirmOpen(false)}
              disabled={busy}
            >
              取消
            </Button>
            <Button
              variant="danger"
              size="sm"
              data-plugin-action="uninstall-confirm"
              onClick={handleConfirmUninstall}
              disabled={busy}
            >
              卸载
            </Button>
          </div>
        }
      >
        <p className="rwb-sp-row-desc">
          确定卸载 {displayedItem?.name} v{displayedItem?.version}（
          <code>{displayedItem?.digest.slice(0, 16)}</code>
          ）？此操作会移除该版本记录与审批投影。
        </p>
      </GlassModal>
    </section>
  );
}
