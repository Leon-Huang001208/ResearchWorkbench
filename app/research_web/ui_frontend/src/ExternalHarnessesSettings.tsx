import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import {
  Badge,
  Button,
  Field,
  GlassModal,
  RefreshButton,
  StateView,
  StatusBanner,
  TightSelect,
  ToggleSwitch,
  notifyToast,
} from './components';
import { cleanHarnessDisplayName, ProviderIcon, ShellIcon } from './icons';

export interface ExternalHarnessProbe {
  harness_id?: string;
  agent_id?: string;
  status: string;
  available: boolean;
  resolved_command?: string;
  version?: string;
  latency_ms?: number;
  message?: string;
  checked_at?: number | string;
  effective_transport?: string;
  acp_command?: string;
}

export interface ExternalHarnessReasoningLevel {
  id: string;
  label: string;
  model_id?: string;
}

export interface ExternalHarnessModelEntry {
  id: string;
  label?: string;
  custom?: boolean;
  enabled: boolean;
  favorite?: boolean;
  order?: number;
  reasoning_levels?: ExternalHarnessReasoningLevel[];
  default_reasoning_effort?: string;
}

export interface ExternalHarnessSpec {
  id: string;
  name: string;
  kind: string;
  adapter_type?: string;
  adapter?: string;
  tier?: string;
  builtin?: boolean;
  enabled?: boolean;
  fingpt_supported?: boolean;
  reports_supported?: boolean;
  available?: boolean;
  status?: string;
  status_label?: string;
  version?: string;
  executable_path?: string;
  resolved_command?: string;
  command?: string;
  args?: string[];
  input_mode?: 'arg' | 'stdin' | string;
  endpoint_url?: string;
  base_url?: string;
  transport?: 'cli' | 'acp' | 'http' | 'ws' | string;
  supports_acp?: boolean;
  acp_command?: string;
  acp_args?: string[];
  preferred_transport?: 'auto' | 'acp' | 'cli' | 'http' | 'ws' | string;
  effective_transport?: 'acp' | 'cli' | 'http' | 'ws' | string;
  resolved_acp_command?: string;
  default_model?: string;
  model?: string;
  models?: Array<string | { id?: string; name?: string }>;
  available_models?: Array<string | { id?: string; name?: string }>;
  all_models?: string[];
  custom_models?: string[];
  hidden_models?: string[];
  model_order?: string[];
  favorite_models?: string[];
  custom_model_entries?: Array<{ id: string; label?: string }>;
  model_labels?: Record<string, string>;
  model_labels_override?: Record<string, string>;
  model_entries?: ExternalHarnessModelEntry[];
  enabled_model_count?: number;
  hidden_model_count?: number;
  total_model_count?: number;
  model_flag?: string;
  description?: string;
  last_probe?: ExternalHarnessProbe | null;
}

export interface ExternalHarnessPreference {
  harness_id?: string;
  effective_harness_id?: string;
  model?: string;
  effective_model?: string;
  mode?: string;
  updated_at?: number | string;
}

export interface ExternalHarnessesResponse {
  allowed?: boolean;
  access_allowed?: boolean;
  reason?: string;
  items?: ExternalHarnessSpec[];
  preference?: ExternalHarnessPreference | null;
  ready_count?: number;
  total_count?: number;
}

interface ProviderDraft {
  isNew: boolean;
  id: string;
  name: string;
  kind: string;
  fingpt_supported: boolean;
  command: string;
  argsText: string;
  transport: 'cli' | 'acp' | 'http' | 'ws';
  preferred_transport: 'auto' | 'acp' | 'cli' | 'http' | 'ws';
  acp_command: string;
  acpArgsText: string;
  endpoint_url: string;
  default_model: string;
  model_flag: string;
  description: string;
  enabled: boolean;
}

interface CustomModelDraft {
  isNew: boolean;
  originalId: string;
  id: string;
  label: string;
}

const EXCLUDED_T3_RE = /t3[_ -]?code/i;

const STATUS_LABELS: Record<string, { label: string; short: string; tone: 'success' | 'warning' | 'danger' | 'neutral' }> = {
  ready: { label: '就绪', short: '可用', tone: 'success' },
  missing_binary: { label: '未安装', short: '未安装', tone: 'warning' },
  not_installed: { label: '未安装', short: '未安装', tone: 'warning' },
  needs_config: { label: '待配置', short: '待配置', tone: 'warning' },
  unconfigured: { label: '待配置', short: '待配置', tone: 'warning' },
  disabled: { label: '已停用', short: '已停用', tone: 'neutral' },
  unreachable: { label: '不可用', short: '不可用', tone: 'danger' },
  error: { label: '不可用', short: '不可用', tone: 'danger' },
};

const PREFERRED_TRANSPORT_OPTIONS: ReadonlyArray<readonly [string, string]> = [
  ['auto', '自动（优先 ACP）'],
  ['acp', '仅 ACP'],
  ['cli', '仅 CLI'],
  ['http', 'HTTP/SSE'],
];

function isOllamaProvider(item: { id?: string; kind?: string }): boolean {
  return item.id === 'builtin-ollama' || item.kind === 'openai_compatible';
}

function statusInfo(item: ExternalHarnessSpec) {
  if (item.enabled === false) return STATUS_LABELS.disabled;
  const key = String(item.status || '').toLowerCase();
  if (STATUS_LABELS[key]) return STATUS_LABELS[key];
  return item.available ? STATUS_LABELS.ready : STATUS_LABELS.not_installed;
}

function resolveModelEntries(item: ExternalHarnessSpec): ExternalHarnessModelEntry[] {
  if (Array.isArray(item.model_entries)) {
    return item.model_entries.map((entry, idx) => ({
      id: String(entry.id || '').trim(),
      label: String(entry.label || item.model_labels?.[entry.id] || entry.id || '').trim(),
      custom: Boolean(entry.custom),
      enabled: entry.enabled !== false,
      favorite: Boolean(entry.favorite),
      order: typeof entry.order === 'number' ? entry.order : idx,
      reasoning_levels: Array.isArray(entry.reasoning_levels) ? entry.reasoning_levels : [],
      default_reasoning_effort: String(entry.default_reasoning_effort || ''),
    })).filter((e) => Boolean(e.id));
  }
  const hiddenSet = new Set((item.hidden_models || []).map((id) => String(id).trim()));
  const favSet = new Set((item.favorite_models || []).map((id) => String(id).trim()));
  const customMap = new Map<string, string>();
  for (const entry of item.custom_model_entries || []) {
    const id = String(entry?.id || '').trim();
    if (id) customMap.set(id, String(entry?.label || '').trim());
  }
  for (const id of item.custom_models || []) {
    const clean = String(id || '').trim();
    if (clean && !customMap.has(clean)) customMap.set(clean, '');
  }
  const labels = item.model_labels || {};
  const rawIds = [
    ...(item.all_models || []),
    ...(item.available_models || []),
    ...(item.models || []),
    ...customMap.keys(),
    ...(item.hidden_models || []),
    item.default_model || '',
    item.model || '',
  ];
  const seen = new Set<string>();
  const out: ExternalHarnessModelEntry[] = [];
  for (const raw of rawIds) {
    const id = String(typeof raw === 'string' ? raw : raw?.id || raw?.name || '').trim();
    if (!id || seen.has(id)) continue;
    seen.add(id);
    const label = customMap.get(id) || labels[id] || (typeof raw === 'object' ? raw?.name : '') || id;
    out.push({
      id,
      label: String(label || id),
      custom: customMap.has(id),
      enabled: !hiddenSet.has(id),
      favorite: favSet.has(id),
      order: out.length,
    });
  }
  return out;
}

function deriveModelConfigPayload(entries: ExternalHarnessModelEntry[], prev: ExternalHarnessSpec) {
  const enabledEntries = entries.filter((e) => e.enabled);
  const hiddenEntries = entries.filter((e) => !e.enabled);
  const hidden_models = hiddenEntries.map((e) => e.id);
  const model_order = enabledEntries.map((e) => e.id);
  const favorite_models = entries.filter((e) => e.favorite).map((e) => e.id);
  const custom_model_entries = entries
    .filter((e) => e.custom)
    .map((e) => ({ id: e.id, ...(e.label && e.label !== e.id ? { label: e.label } : {}) }));
  const model_labels_override: Record<string, string> = { ...(prev.model_labels_override || {}) };
  for (const entry of entries) {
    if (entry.custom && entry.label && entry.label !== entry.id) {
      model_labels_override[entry.id] = entry.label;
    } else if (entry.custom && entry.label === entry.id) {
      delete model_labels_override[entry.id];
    }
  }
  return {
    hidden_models,
    model_order,
    favorite_models,
    custom_model_entries,
    model_labels_override,
  };
}

function emptyCustomProviderDraft(): ProviderDraft {
  return {
    isNew: true,
    id: '',
    name: '',
    kind: 'local_cli',
    fingpt_supported: true,
    command: '',
    argsText: '-p\n{prompt}',
    transport: 'cli',
    preferred_transport: 'auto',
    acp_command: '',
    acpArgsText: '',
    endpoint_url: '',
    default_model: '',
    model_flag: '--model',
    description: '',
    enabled: true,
  };
}

function draftFromProvider(item: ExternalHarnessSpec): ProviderDraft {
  const transportRaw = String(item.transport || (item.endpoint_url || item.base_url ? 'http' : 'cli')).toLowerCase();
  const transport: 'cli' | 'acp' | 'http' | 'ws' =
    transportRaw === 'acp' || transportRaw === 'http' || transportRaw === 'ws' ? transportRaw : 'cli';
  const prefRaw = String(item.preferred_transport || 'auto').toLowerCase();
  const preferred_transport: 'auto' | 'acp' | 'cli' | 'http' | 'ws' =
    prefRaw === 'acp' || prefRaw === 'cli' || prefRaw === 'http' || prefRaw === 'ws' ? prefRaw : 'auto';
  return {
    isNew: false,
    id: item.id,
    name: item.name,
    kind: item.kind || 'local_cli',
    fingpt_supported: item.fingpt_supported !== false,
    command: item.command || '',
    argsText: Array.isArray(item.args) ? item.args.join('\n') : '',
    transport,
    preferred_transport,
    acp_command: item.acp_command || '',
    acpArgsText: Array.isArray(item.acp_args) ? item.acp_args.join('\n') : '',
    endpoint_url: item.base_url || item.endpoint_url || '',
    default_model: item.default_model || item.model || '',
    model_flag: item.model_flag ?? '--model',
    description: item.description || '',
    enabled: item.enabled !== false,
  };
}

function emitHarnessesUpdated(payload?: { items?: ExternalHarnessSpec[]; preference?: ExternalHarnessPreference | null }) {
  if (typeof window !== 'undefined' && typeof window.dispatchEvent === 'function') {
    window.dispatchEvent(new CustomEvent('rwb:harnesses-updated', { detail: payload ? { payload } : undefined }));
  }
}

const SCOPE_ALL_QUERY = '?scope=all&include_disabled=true';

function mergeHarnessItems(
  prev: ExternalHarnessSpec[],
  responseItems?: ExternalHarnessSpec[],
  updatedItem?: ExternalHarnessSpec | null,
  deletedId?: string,
): ExternalHarnessSpec[] {
  const base = deletedId ? prev.filter((it) => it.id !== deletedId) : prev;
  if (Array.isArray(responseItems)) {
    const respIds = new Set(responseItems.map((it) => it.id));
    const missingFromResp = base.filter((it) => !respIds.has(it.id));
    if (missingFromResp.length === 0) {
      return responseItems;
    }
    const respMap = new Map(responseItems.map((it) => [it.id, it]));
    const merged = base.map((it) => {
      const fromResp = respMap.get(it.id);
      if (fromResp) return { ...it, ...fromResp };
      if (updatedItem && it.id === updatedItem.id) return { ...it, ...updatedItem };
      return it;
    });
    const prevIds = new Set(base.map((it) => it.id));
    for (const item of responseItems) {
      if (!prevIds.has(item.id)) merged.push(item);
    }
    if (updatedItem && !prevIds.has(updatedItem.id) && !respMap.has(updatedItem.id)) {
      merged.push(updatedItem);
    }
    return merged;
  }
  if (updatedItem) {
    const exists = base.some((it) => it.id === updatedItem.id);
    return exists
      ? base.map((it) => (it.id === updatedItem.id ? { ...it, ...updatedItem } : it))
      : [...base, updatedItem];
  }
  return base;
}

const defaultFetch: typeof fetch = (input, init) => globalThis.fetch(input, init);

export function ExternalHarnessesSettings({
  api = '/api/research',
  fetcher,
  fallback = null,
  onHarnessesChange,
}: {
  api?: string;
  fetcher?: typeof fetch;
  fallback?: ReactNode;
  onHarnessesChange?: (res: ExternalHarnessesResponse) => void;
}) {
  const fetcherRef = useRef<typeof fetch | undefined>(fetcher);
  fetcherRef.current = fetcher;
  const onHarnessesChangeRef = useRef(onHarnessesChange);
  onHarnessesChangeRef.current = onHarnessesChange;
  const [allowed, setAllowed] = useState<boolean | null>(null);
  const [items, setItems] = useState<ExternalHarnessSpec[]>([]);
  const [preference, setPreference] = useState<ExternalHarnessPreference | null>(null);
  const [selectedId, setSelectedId] = useState('');
  const [modelQuery, setModelQuery] = useState('');
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [modalError, setModalError] = useState('');
  const [busyId, setBusyId] = useState('');
  const [editing, setEditing] = useState<ProviderDraft | null>(null);
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [modelEditing, setModelEditing] = useState<CustomModelDraft | null>(null);
  const [saving, setSaving] = useState(false);

  const requestJson = useCallback(
    async <T,>(path: string, init?: RequestInit): Promise<{ status: number; ok: boolean; data: T }> => {
      const headers: Record<string, string> = {
        Accept: 'application/json',
        ...(init?.body ? { 'Content-Type': 'application/json' } : {}),
        ...(init?.method && init.method !== 'GET' ? { 'X-Research-User-Action': '?1' } : {}),
      };
      const hostUser = (globalThis as { __RWB_USER_ID__?: string }).__RWB_USER_ID__;
      if (hostUser) headers['X-RWB-Page-User'] = String(hostUser);
      const activeFetch = fetcherRef.current || defaultFetch;
      const res = await activeFetch(`${api}${path}`, {
        credentials: 'same-origin',
        cache: 'no-store',
        ...init,
        headers: { ...headers, ...(init?.headers as Record<string, string> | undefined) },
      });
      const data = (await res.json().catch(() => ({}))) as T;
      return { status: res.status, ok: res.ok, data };
    },
    [api],
  );

  const load = useCallback(
    async (silent = false) => {
      if (silent) setRefreshing(true);
      else setLoading(true);
      setError('');
      try {
        const { status, ok, data } = await requestJson<
          ExternalHarnessesResponse & { error?: { code?: string; message?: string } }
        >(`/harnesses${SCOPE_ALL_QUERY}`);
        if (
          status === 403 ||
          data?.error?.code === 'external_harness_forbidden' ||
          data?.allowed === false ||
          data?.access_allowed === false
        ) {
          setAllowed(false);
          setItems([]);
          setPreference(null);
          return;
        }
        if (!ok) {
          throw new Error(data?.error?.message || `读取外部 Agent 失败（HTTP ${status}）`);
        }
        setAllowed(true);
        const list = Array.isArray(data.items) ? data.items : [];
        setItems(list);
        setPreference(data.preference || null);
        onHarnessesChangeRef.current?.(data);
      } catch (err) {
        setError((err as Error).message || '读取外部 Agent 失败');
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [requestJson],
  );

  useEffect(() => {
    void load(false);
  }, [load]);

  const { fingptItems, reportsOnlyItems, allVisibleItems } = useMemo(() => {
    const seen = new Set<string>();
    const fg: ExternalHarnessSpec[] = [];
    const ro: ExternalHarnessSpec[] = [];
    for (const item of items) {
      if (!item?.id || seen.has(item.id)) continue;
      if (EXCLUDED_T3_RE.test(`${item.id} ${item.name} ${item.command || ''}`)) continue;
      seen.add(item.id);
      if (item.fingpt_supported !== false) fg.push(item);
      else ro.push(item);
    }
    return { fingptItems: fg, reportsOnlyItems: ro, allVisibleItems: [...fg, ...ro] };
  }, [items]);

  const effectiveDefaultId = preference?.effective_harness_id || preference?.harness_id || '';

  useEffect(() => {
    if (!allVisibleItems.length) return;
    if (selectedId && allVisibleItems.some((it) => it.id === selectedId)) return;
    const preferred = allVisibleItems.find((it) => it.id === effectiveDefaultId);
    setSelectedId(preferred?.id || allVisibleItems[0].id);
  }, [allVisibleItems, effectiveDefaultId, selectedId]);

  const selectedItem = useMemo(
    () => allVisibleItems.find((it) => it.id === selectedId) || allVisibleItems[0] || null,
    [allVisibleItems, selectedId],
  );

  const selectedEntries = useMemo(
    () => (selectedItem ? resolveModelEntries(selectedItem) : []),
    [selectedItem],
  );

  const enabledEntries = useMemo(() => selectedEntries.filter((e) => e.enabled), [selectedEntries]);
  const hiddenEntries = useMemo(() => selectedEntries.filter((e) => !e.enabled), [selectedEntries]);

  const normalizedQuery = modelQuery.trim().toLowerCase();
  const filteredEnabled = useMemo(
    () =>
      !normalizedQuery
        ? enabledEntries
        : enabledEntries.filter(
            (e) =>
              e.id.toLowerCase().includes(normalizedQuery) ||
              (e.label || '').toLowerCase().includes(normalizedQuery),
          ),
    [enabledEntries, normalizedQuery],
  );
  const filteredHidden = useMemo(
    () =>
      !normalizedQuery
        ? hiddenEntries
        : hiddenEntries.filter(
            (e) =>
              e.id.toLowerCase().includes(normalizedQuery) ||
              (e.label || '').toLowerCase().includes(normalizedQuery),
          ),
    [hiddenEntries, normalizedQuery],
  );

  const closeProviderEditor = useCallback(() => {
    setEditing(null);
    setAdvancedOpen(false);
    setModalError('');
  }, []);

  const closeModelEditor = useCallback(() => {
    setModelEditing(null);
    setModalError('');
  }, []);

  const persistProviderPatch = useCallback(
    async (target: ExternalHarnessSpec, patch: Record<string, unknown>, optimisticSpec: ExternalHarnessSpec) => {
      const snapshot = items;
      setItems((prev) => prev.map((it) => (it.id === target.id ? optimisticSpec : it)));
      try {
        const { ok, status, data } = await requestJson<
          ExternalHarnessesResponse & {
            item?: ExternalHarnessSpec;
            harness?: ExternalHarnessSpec;
            error?: { message?: string };
          }
        >(`/harnesses/${encodeURIComponent(target.id)}${SCOPE_ALL_QUERY}`, {
          method: 'PUT',
          body: JSON.stringify(patch),
        });
        if (!ok) throw new Error(data?.error?.message || `更新失败（HTTP ${status}）`);
        const updated = data.item || data.harness;
        const nextItems = mergeHarnessItems(snapshot, data.items, updated || optimisticSpec);
        setItems(nextItems);
        const nextPref = data.preference !== undefined ? data.preference : preference;
        if (data.preference !== undefined) setPreference(data.preference);
        emitHarnessesUpdated({ items: nextItems, preference: nextPref });
        return true;
      } catch (err) {
        setItems(snapshot);
        notifyToast((err as Error).message || '更新失败，已恢复原状态', { tone: 'error' });
        return false;
      }
    },
    [items, preference, requestJson],
  );

  async function handleToggleProvider(item: ExternalHarnessSpec, nextEnabled: boolean) {
    const optimistic: ExternalHarnessSpec = {
      ...item,
      enabled: nextEnabled,
      status: nextEnabled ? (item.available ? 'ready' : item.status === 'disabled' ? 'ready' : item.status) : 'disabled',
    };
    await persistProviderPatch(item, { enabled: nextEnabled }, optimistic);
  }

  async function updateSelectedModelEntries(nextEntries: ExternalHarnessModelEntry[]) {
    if (!selectedItem) return false;
    const normalized = [
      ...nextEntries.filter((e) => e.enabled).map((e, idx) => ({ ...e, order: idx })),
      ...nextEntries.filter((e) => !e.enabled).map((e, idx) => ({ ...e, order: idx + nextEntries.length })),
    ];
    const patch = deriveModelConfigPayload(normalized, selectedItem);
    const optimistic: ExternalHarnessSpec = {
      ...selectedItem,
      ...patch,
      model_entries: normalized,
      models: patch.model_order,
      available_models: patch.model_order,
      enabled_model_count: patch.model_order.length,
      hidden_model_count: patch.hidden_models.length,
      total_model_count: normalized.length,
    };
    return persistProviderPatch(selectedItem, patch, optimistic);
  }

  function handleToggleModel(modelId: string, nextEnabled: boolean) {
    const next = selectedEntries.map((entry) =>
      entry.id === modelId ? { ...entry, enabled: nextEnabled } : entry,
    );
    void updateSelectedModelEntries(next);
  }

  function handleBulkModels(nextEnabled: boolean) {
    const next = selectedEntries.map((entry) => ({ ...entry, enabled: nextEnabled }));
    void updateSelectedModelEntries(next);
  }

  function handleToggleFavorite(modelId: string) {
    const next = selectedEntries.map((entry) =>
      entry.id === modelId ? { ...entry, favorite: !entry.favorite } : entry,
    );
    void updateSelectedModelEntries(next);
  }

  function handleMoveEnabledModel(modelId: string, delta: -1 | 1) {
    const enabled = [...enabledEntries];
    const idx = enabled.findIndex((e) => e.id === modelId);
    const targetIdx = idx + delta;
    if (idx < 0 || targetIdx < 0 || targetIdx >= enabled.length) return;
    [enabled[idx], enabled[targetIdx]] = [enabled[targetIdx], enabled[idx]];
    void updateSelectedModelEntries([...enabled, ...hiddenEntries]);
  }

  async function handleSaveCustomModel() {
    if (!selectedItem || !modelEditing) return;
    const id = modelEditing.id.trim();
    const label = modelEditing.label.trim() || id;
    if (!id) {
      setModalError('请填写模型 ID');
      return;
    }
    if (
      modelEditing.isNew &&
      selectedEntries.some((entry) => entry.id === id)
    ) {
      setModalError(`模型「${id}」已存在`);
      return;
    }
    setSaving(true);
    setModalError('');
    try {
      const next = modelEditing.isNew
        ? [
            ...enabledEntries,
            { id, label, custom: true, enabled: true, favorite: false, order: enabledEntries.length },
            ...hiddenEntries,
          ]
        : selectedEntries.map((entry) =>
            entry.id === modelEditing.originalId ? { ...entry, id, label, custom: true } : entry,
          );
      const ok = await updateSelectedModelEntries(next);
      if (ok) {
        closeModelEditor();
        notifyToast(modelEditing.isNew ? `已添加自定义模型「${label}」` : `已更新模型「${label}」`, {
          tone: 'success',
        });
      }
    } finally {
      setSaving(false);
    }
  }

  function handleDeleteCustomModel(modelId: string) {
    const next = selectedEntries.filter((entry) => entry.id !== modelId);
    void updateSelectedModelEntries(next);
  }

  async function handleSaveProvider() {
    if (!editing) return;
    setSaving(true);
    setModalError('');
    try {
      const ollamaEdit = !editing.isNew && isOllamaProvider(editing);
      let payload: Record<string, unknown>;
      if (ollamaEdit) {
        const apiUrl = editing.endpoint_url.trim();
        const modelName = editing.default_model.trim();
        payload = {
          name: editing.name.trim(),
          base_url: apiUrl,
          endpoint_url: apiUrl,
          model: modelName,
          default_model: modelName,
          enabled: editing.enabled,
        };
      } else {
        const args = editing.argsText
          .split('\n')
          .map((line) => line.trim())
          .filter(Boolean);
        const acp_args = editing.acpArgsText
          .split('\n')
          .map((line) => line.trim())
          .filter(Boolean);
        const acp_command = editing.acp_command.trim();
        const nextTransport: 'cli' | 'acp' | 'http' | 'ws' =
          editing.preferred_transport === 'auto'
            ? editing.endpoint_url.trim() && (editing.transport === 'http' || editing.transport === 'ws')
              ? editing.transport
              : 'cli'
            : editing.preferred_transport;
        payload = {
          name: editing.name.trim(),
          ...(editing.isNew ? { kind: editing.kind } : {}),
          command: editing.command.trim(),
          args,
          transport: nextTransport,
          preferred_transport: editing.preferred_transport,
          acp_command,
          acp_args,
          endpoint_url: editing.endpoint_url.trim(),
          model_flag: editing.model_flag.trim(),
          default_model: editing.default_model.trim(),
          model: editing.default_model.trim(),
          description: editing.description.trim(),
          enabled: editing.enabled,
          fingpt_supported: editing.fingpt_supported,
        };
      }
      const path = editing.isNew
        ? `/harnesses${SCOPE_ALL_QUERY}`
        : `/harnesses/${encodeURIComponent(editing.id)}${SCOPE_ALL_QUERY}`;
      const method = editing.isNew ? 'POST' : 'PUT';
      const { ok, status, data } = await requestJson<
        ExternalHarnessesResponse & {
          item?: ExternalHarnessSpec;
          harness?: ExternalHarnessSpec;
          error?: { message?: string };
        }
      >(path, { method, body: JSON.stringify(payload) });
      if (!ok) throw new Error(data?.error?.message || `保存失败（HTTP ${status}）`);
      const savedItem = data.item || data.harness;
      let nextItems = items;
      if (Array.isArray(data.items) || savedItem) {
        nextItems = mergeHarnessItems(items, data.items, savedItem || null);
        setItems(nextItems);
      } else {
        await load(true);
      }
      if (savedItem?.id) setSelectedId(savedItem.id);
      const nextPref = data.preference !== undefined ? data.preference : preference;
      if (data.preference !== undefined) setPreference(data.preference);
      closeProviderEditor();
      emitHarnessesUpdated({ items: nextItems, preference: nextPref });
      notifyToast(`已保存「${savedItem?.name || editing.name}」`, { tone: 'success' });
    } catch (err) {
      setModalError((err as Error).message || '保存配置失败');
    } finally {
      setSaving(false);
    }
  }

  async function handleDeleteProvider(item: ExternalHarnessSpec) {
    setBusyId(item.id);
    setError('');
    try {
      const { ok, status, data } = await requestJson<
        ExternalHarnessesResponse & { deleted?: string; error?: { message?: string } }
      >(`/harnesses/${encodeURIComponent(item.id)}${SCOPE_ALL_QUERY}`, { method: 'DELETE' });
      if (!ok) throw new Error(data?.error?.message || `删除失败（HTTP ${status}）`);
      const nextItems = mergeHarnessItems(items, data.items, null, item.id);
      setItems(nextItems);
      const nextPref = data.preference !== undefined ? data.preference : preference;
      if (data.preference !== undefined) setPreference(data.preference);
      if (selectedId === item.id) setSelectedId('');
      emitHarnessesUpdated({ items: nextItems, preference: nextPref });
      notifyToast(`已移除提供方「${item.name}」`, { tone: 'info' });
    } catch (err) {
      notifyToast((err as Error).message || '删除失败', { tone: 'error' });
    } finally {
      setBusyId('');
    }
  }

  // Non-primary / unauthorized account: hide external harness controls cleanly (or render Reports fallback)
  if (allowed === false) {
    return fallback ? <>{fallback}</> : null;
  }

  const editingOllama = Boolean(editing && !editing.isNew && isOllamaProvider(editing));

  const renderProviderListRow = (item: ExternalHarnessSpec) => {
    const st = statusInfo(item);
    const active = selectedItem?.id === item.id;
    const ver = item.last_probe?.version || item.version || '';
    const verLabel = ver ? `v${ver.replace(/^v/i, '')}` : '';
    const isEnabled = item.enabled !== false;

    return (
      <div
        key={item.id}
        className="rwb-hm-provider-item"
        data-harness-row={item.id}
        data-active={active || undefined}
      >
        <button
          type="button"
          className="rwb-hm-provider-select"
          aria-pressed={active}
          onClick={() => {
            setSelectedId(item.id);
            setModelQuery('');
          }}
        >
          <span className="rwb-hm-provider-top">
            <ProviderIcon id={item.id} kind={item.kind} size={16} className="rwb-hm-provider-icon" />
            <span className="rwb-hm-provider-name">
              {cleanHarnessDisplayName(item.name)}
            </span>
          </span>
          <span className="rwb-hm-provider-meta">
            <span className="rwb-hm-provider-sub" data-tone={st.tone}>
              {st.short}
            </span>
            {verLabel && <span className="rwb-hm-provider-ver">· {verLabel}</span>}
          </span>
        </button>
        <div className="rwb-hm-provider-toggle">
          <ToggleSwitch
            label=""
            aria-label={`启用 ${cleanHarnessDisplayName(item.name)}`}
            checked={isEnabled}
            onChange={(e) => void handleToggleProvider(item, e.target.checked)}
          />
        </div>
      </div>
    );
  };

  const selectedStatus = selectedItem ? statusInfo(selectedItem) : null;
  const selectedFingptOk = selectedItem ? selectedItem.fingpt_supported !== false : false;
  const selectedLocation = selectedItem
    ? selectedItem.base_url ||
      selectedItem.endpoint_url ||
      selectedItem.executable_path ||
      selectedItem.resolved_command ||
      selectedItem.command ||
      ''
    : '';
  const selectedVersion = selectedItem ? selectedItem.last_probe?.version || selectedItem.version || '' : '';
  const selectedEffectiveTransport = selectedItem
    ? String(selectedItem.last_probe?.effective_transport || selectedItem.effective_transport || '')
        .trim()
        .toLowerCase()
    : '';
  const selectedCanEdit = Boolean(selectedItem && (!selectedItem.builtin || isOllamaProvider(selectedItem)));
  const isReportsOnlyDesktop = Boolean(
    selectedItem && !selectedFingptOk && selectedItem.kind === 'desktop_app' && selectedEntries.length === 0,
  );

  return (
    <div className="rwb-sp-group" data-external-harnesses-settings="">
      <div className="rwb-sp-group-header">
        <h2 className="rwb-sp-group-title">外部 Agent 与 Harness 底座</h2>
        <div className="rwb-action-row">
          <RefreshButton loading={refreshing} aria-label="刷新全部" onClick={() => void load(true)} />
        </div>
      </div>

      {error && <StatusBanner tone="danger">{error}</StatusBanner>}

      {loading && !allVisibleItems.length ? (
        <StateView variant="loading" layout="detail" title="正在扫描外部 Agent…" />
      ) : !allVisibleItems.length ? (
        <div className="rwb-sp-card">
          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-desc">未发现可用的外部 Agent，可添加自定义提供方。</span>
            </div>
            <div className="rwb-sp-row-control">
              <Button
                size="sm"
                variant="primary"
                onClick={() => {
                  setModalError('');
                  setEditing(emptyCustomProviderDraft());
                }}
              >
                <ShellIcon name="plus" />
                <span>添加提供方</span>
              </Button>
            </div>
          </div>
        </div>
      ) : (
        <div className="rwb-hm-shell" data-harness-master-detail="">
          <aside className="rwb-hm-sidebar" aria-label="外部 Agent 提供方" data-harness-list="">
            <div className="rwb-hm-sidebar-list">
              {fingptItems.map(renderProviderListRow)}
              {reportsOnlyItems.length > 0 && (
                <>
                  <div className="rwb-hm-sidebar-divider">仅用于报告工作流</div>
                  {reportsOnlyItems.map(renderProviderListRow)}
                </>
              )}
            </div>
            <div className="rwb-hm-sidebar-footer">
              <Button
                size="sm"
                variant="ghost"
                onClick={() => {
                  setModalError('');
                  setEditing(emptyCustomProviderDraft());
                }}
              >
                <ShellIcon name="plus" />
                <span>添加提供方</span>
              </Button>
            </div>
          </aside>

          <section className="rwb-hm-detail" aria-label="模型与提供方配置" data-harness-detail={selectedItem?.id || ''}>
            {selectedItem && selectedStatus ? (
              <>
                <header className="rwb-hm-detail-head">
                  <div className="rwb-hm-detail-title-col">
                    <div className="rwb-action-row">
                      <ProviderIcon id={selectedItem.id} kind={selectedItem.kind} size={18} className="rwb-hm-detail-icon" />
                      <strong className="rwb-hm-detail-name">{cleanHarnessDisplayName(selectedItem.name)}</strong>
                      <Badge
                        size="sm"
                        tone={selectedStatus.tone}
                        data-harness-status={selectedItem.status || (selectedItem.available ? 'ready' : 'not_installed')}
                      >
                        {selectedStatus.label}
                      </Badge>
                      {selectedEffectiveTransport === 'acp' && (
                        <Badge size="sm" tone="neutral" data-harness-transport="acp">
                          ACP
                        </Badge>
                      )}
                      {!selectedFingptOk && (
                        <Badge size="sm" tone="neutral" data-harness-scope="reports">
                          仅报告
                        </Badge>
                      )}
                    </div>
                    {(selectedLocation || selectedVersion || selectedItem.status_label) && (
                      <span
                        className="rwb-sp-row-desc"
                        data-tooltip={[selectedLocation, selectedVersion ? `v${selectedVersion.replace(/^v/i, '')}` : '', selectedItem.status_label].filter(Boolean).join(' · ')}
                      >
                        {[
                          selectedLocation,
                          selectedVersion ? `v${selectedVersion.replace(/^v/i, '')}` : '',
                          !selectedLocation ? selectedItem.status_label : '',
                        ]
                          .filter(Boolean)
                          .join(' · ')}
                      </span>
                    )}
                  </div>
                  {(selectedCanEdit || !selectedItem.builtin) && (
                    <div className="rwb-action-row rwb-hm-detail-actions">
                      {selectedCanEdit && (
                        <Button
                          size="sm"
                          variant="ghost"
                          aria-label={`配置 ${selectedItem.name}`}
                          data-tooltip="配置"
                          onClick={() => {
                            setModalError('');
                            setEditing(draftFromProvider(selectedItem));
                          }}
                        >
                          <ShellIcon name="edit" />
                        </Button>
                      )}
                      {!selectedItem.builtin && (
                        <Button
                          size="sm"
                          variant="danger"
                          aria-label={`删除 ${selectedItem.name}`}
                          data-tooltip="删除"
                          disabled={busyId === selectedItem.id}
                          onClick={() => void handleDeleteProvider(selectedItem)}
                        >
                          <ShellIcon name="trash" />
                        </Button>
                      )}
                    </div>
                  )}
                </header>

                {isReportsOnlyDesktop ? (
                  <p className="rwb-hm-empty-note">桌面端应用仅用于报告工作流，不暴露于 FinGPT 模型选择器。</p>
                ) : (
                  <div className="rwb-hm-models-panel">
                    <div className="rwb-hm-model-toolbar">
                      <input
                        type="search"
                        className="rwb-harness-input rwb-hm-model-search"
                        aria-label="筛选模型"
                        placeholder="筛选模型"
                        value={modelQuery}
                        onChange={(e) => setModelQuery(e.target.value)}
                      />
                      <span className="rwb-hm-count is-num">
                        {enabledEntries.length} 模型
                        {hiddenEntries.length > 0 ? ` · ${hiddenEntries.length} 已隐藏` : ''}
                      </span>
                      <div className="rwb-action-row rwb-hm-bulk-actions">
                        {selectedEntries.length > 0 &&
                          (enabledEntries.length > 0 ? (
                            <Button size="sm" variant="ghost" onClick={() => handleBulkModels(false)}>
                              全部停用
                            </Button>
                          ) : (
                            <Button size="sm" variant="ghost" onClick={() => handleBulkModels(true)}>
                              全部启用
                            </Button>
                          ))}
                        <Button
                          size="sm"
                          variant="primary"
                          onClick={() => {
                            setModalError('');
                            setModelEditing({ isNew: true, originalId: '', id: '', label: '' });
                          }}
                        >
                          <ShellIcon name="plus" />
                          <span>添加自定义模型</span>
                        </Button>
                      </div>
                    </div>

                    {filteredEnabled.length === 0 && filteredHidden.length === 0 ? (
                      <p className="rwb-hm-empty-note">
                        {normalizedQuery
                          ? '没有匹配的模型。'
                          : '未发现枚举模型；FinGPT 将跟随该 CLI 的当前默认模型，也可手动添加自定义模型。'}
                      </p>
                    ) : (
                      <>
                        {filteredEnabled.length > 0 && (
                          <div className="rwb-hm-model-list" data-enabled-models="">
                            {filteredEnabled.map((entry) => {
                              const pos = enabledEntries.findIndex((e) => e.id === entry.id);
                              const showSubId = Boolean(entry.label && entry.label !== entry.id);
                              return (
                                <div
                                  key={entry.id}
                                  className="rwb-hm-model-row"
                                  data-model-row={entry.id}
                                  data-enabled="true"
                                >
                                  <Button
                                    size="sm"
                                    variant="ghost"
                                    className="rwb-hm-star-btn"
                                    pressed={Boolean(entry.favorite)}
                                    data-favorite={entry.favorite || undefined}
                                    aria-label={entry.favorite ? `取消收藏 ${entry.label || entry.id}` : `收藏 ${entry.label || entry.id}`}
                                    data-tooltip={entry.favorite ? '取消收藏' : '收藏'}
                                    onClick={() => handleToggleFavorite(entry.id)}
                                  >
                                    <ShellIcon name="star" />
                                  </Button>
                                  <div className="rwb-hm-model-copy">
                                    <div className="rwb-action-row">
                                      <span className="rwb-hm-model-label" data-tooltip={entry.label || entry.id}>
                                        {entry.label || entry.id}
                                      </span>
                                      {entry.reasoning_levels && entry.reasoning_levels.length > 0 && (
                                        <Badge size="sm" tone="neutral" data-reasoning-count={entry.reasoning_levels.length}>
                                          {entry.reasoning_levels.length} 档思考
                                        </Badge>
                                      )}
                                      {entry.custom && (
                                        <Badge size="sm" tone="neutral">
                                          自定义
                                        </Badge>
                                      )}
                                    </div>
                                    {showSubId && (
                                      <code className="rwb-hm-model-id" data-tooltip={entry.id}>
                                        {entry.id}
                                      </code>
                                    )}
                                  </div>
                                  <div className="rwb-hm-model-actions">
                                    <Button
                                      size="sm"
                                      variant="ghost"
                                      disabled={pos <= 0}
                                      aria-label={`上移 ${entry.label || entry.id}`}
                                      data-tooltip="上移"
                                      onClick={() => handleMoveEnabledModel(entry.id, -1)}
                                    >
                                      <ShellIcon name="arrowUp" />
                                    </Button>
                                    <Button
                                      size="sm"
                                      variant="ghost"
                                      disabled={pos < 0 || pos >= enabledEntries.length - 1}
                                      aria-label={`下移 ${entry.label || entry.id}`}
                                      data-tooltip="下移"
                                      onClick={() => handleMoveEnabledModel(entry.id, 1)}
                                    >
                                      <ShellIcon name="arrowDown" />
                                    </Button>
                                    {entry.custom && (
                                      <>
                                        <Button
                                          size="sm"
                                          variant="ghost"
                                          aria-label={`编辑模型 ${entry.label || entry.id}`}
                                          data-tooltip="编辑"
                                          onClick={() => {
                                            setModalError('');
                                            setModelEditing({
                                              isNew: false,
                                              originalId: entry.id,
                                              id: entry.id,
                                              label: entry.label || entry.id,
                                            });
                                          }}
                                        >
                                          <ShellIcon name="edit" />
                                        </Button>
                                        <Button
                                          size="sm"
                                          variant="ghost"
                                          aria-label={`删除模型 ${entry.label || entry.id}`}
                                          data-tooltip="删除"
                                          onClick={() => handleDeleteCustomModel(entry.id)}
                                        >
                                          <ShellIcon name="close" />
                                        </Button>
                                      </>
                                    )}
                                    <ToggleSwitch
                                      label=""
                                      aria-label={`在选择器中显示 ${entry.label || entry.id}`}
                                      checked={true}
                                      onChange={() => handleToggleModel(entry.id, false)}
                                    />
                                  </div>
                                </div>
                              );
                            })}
                          </div>
                        )}

                        {filteredHidden.length > 0 && (
                          <div className="rwb-hm-hidden-section" data-hidden-models="">
                            <div className="rwb-hm-hidden-head">
                              <span>已在选择器中隐藏</span>
                              <span className="is-num">{filteredHidden.length}</span>
                            </div>
                            <div className="rwb-hm-model-list">
                              {filteredHidden.map((entry) => {
                                const showSubId = Boolean(entry.label && entry.label !== entry.id);
                                return (
                                  <div
                                    key={entry.id}
                                    className="rwb-hm-model-row is-hidden"
                                    data-model-row={entry.id}
                                    data-enabled="false"
                                  >
                                    <div className="rwb-hm-model-copy">
                                      <div className="rwb-action-row">
                                        <span className="rwb-hm-model-label" data-tooltip={entry.label || entry.id}>
                                          {entry.label || entry.id}
                                        </span>
                                        {entry.reasoning_levels && entry.reasoning_levels.length > 0 && (
                                          <Badge size="sm" tone="neutral" data-reasoning-count={entry.reasoning_levels.length}>
                                            {entry.reasoning_levels.length} 档思考
                                          </Badge>
                                        )}
                                        {entry.custom && (
                                          <Badge size="sm" tone="neutral">
                                            自定义
                                          </Badge>
                                        )}
                                      </div>
                                      {showSubId && (
                                        <code className="rwb-hm-model-id" data-tooltip={entry.id}>
                                          {entry.id}
                                        </code>
                                      )}
                                    </div>
                                    <div className="rwb-hm-model-actions">
                                      {entry.custom && (
                                        <>
                                          <Button
                                            size="sm"
                                            variant="ghost"
                                            aria-label={`编辑模型 ${entry.label || entry.id}`}
                                            data-tooltip="编辑"
                                            onClick={() => {
                                              setModalError('');
                                              setModelEditing({
                                                isNew: false,
                                                originalId: entry.id,
                                                id: entry.id,
                                                label: entry.label || entry.id,
                                              });
                                            }}
                                          >
                                            <ShellIcon name="edit" />
                                          </Button>
                                          <Button
                                            size="sm"
                                            variant="ghost"
                                            aria-label={`删除模型 ${entry.label || entry.id}`}
                                            data-tooltip="删除"
                                            onClick={() => handleDeleteCustomModel(entry.id)}
                                          >
                                            <ShellIcon name="close" />
                                          </Button>
                                        </>
                                      )}
                                      <ToggleSwitch
                                        label=""
                                        aria-label={`在选择器中启用 ${entry.label || entry.id}`}
                                        checked={false}
                                        onChange={() => handleToggleModel(entry.id, true)}
                                      />
                                    </div>
                                  </div>
                                );
                              })}
                            </div>
                          </div>
                        )}
                      </>
                    )}
                  </div>
                )}
              </>
            ) : null}
          </section>
        </div>
      )}

      <GlassModal
        open={Boolean(editing)}
        size="sm"
        title={editing ? (editing.isNew ? '添加提供方' : `配置 · ${editing.name}`) : ''}
        onClose={closeProviderEditor}
        footer={
          editing ? (
            <>
              <Button size="sm" variant="ghost" onClick={closeProviderEditor}>
                取消
              </Button>
              <Button
                size="sm"
                variant="primary"
                pending={saving}
                disabled={
                  editingOllama
                    ? !editing.default_model.trim() && editing.enabled
                    : !editing.name.trim() ||
                      (editing.isNew && !editing.command.trim() && !editing.acp_command.trim())
                }
                onClick={() => void handleSaveProvider()}
              >
                保存
              </Button>
            </>
          ) : undefined
        }
      >
        {editing ? (
          <div className="rwb-harness-modal-form" data-harness-editor="">
            {modalError && <StatusBanner tone="danger">{modalError}</StatusBanner>}

            {editingOllama ? (
              <>
                <Field label="API 地址">
                  {(attrs) => (
                    <input
                      {...attrs}
                      className="rwb-harness-input"
                      value={editing.endpoint_url}
                      placeholder="http://127.0.0.1:11434/v1"
                      onChange={(e) => setEditing({ ...editing, endpoint_url: e.target.value })}
                    />
                  )}
                </Field>
                <Field label="模型名称" required>
                  {(attrs) => (
                    <input
                      {...attrs}
                      className="rwb-harness-input"
                      value={editing.default_model}
                      placeholder="如 qwen2.5:14b"
                      onChange={(e) => setEditing({ ...editing, default_model: e.target.value })}
                    />
                  )}
                </Field>
              </>
            ) : (
              <>
                <Field label="名称" required>
                  {(attrs) => (
                    <input
                      {...attrs}
                      className="rwb-harness-input"
                      value={editing.name}
                      disabled={!editing.isNew}
                      placeholder="如 My Agent"
                      onChange={(e) => setEditing({ ...editing, name: e.target.value })}
                    />
                  )}
                </Field>
                <Field label="CLI 命令" required={editing.isNew && !editing.acp_command.trim()}>
                  {(attrs) => (
                    <input
                      {...attrs}
                      className="rwb-harness-input"
                      value={editing.command}
                      placeholder="如 my-agent"
                      onChange={(e) => setEditing({ ...editing, command: e.target.value })}
                    />
                  )}
                </Field>
                <Field label="默认模型">
                  {(attrs) => (
                    <input
                      {...attrs}
                      className="rwb-harness-input"
                      value={editing.default_model}
                      placeholder="留空跟随 CLI 默认"
                      onChange={(e) => setEditing({ ...editing, default_model: e.target.value })}
                    />
                  )}
                </Field>

                <div className="rwb-hm-advanced" data-open={advancedOpen || undefined}>
                  <button
                    type="button"
                    className="rwb-hm-advanced-trigger"
                    aria-expanded={advancedOpen}
                    onClick={() => setAdvancedOpen((prev) => !prev)}
                  >
                    <ShellIcon name="chevronRight" className="ui-icon rwb-hm-advanced-chevron" />
                    <span>高级选项</span>
                  </button>
                  {advancedOpen && (
                    <div className="rwb-hm-advanced-body" data-harness-advanced-body="">
                      <div className="rwb-hm-advanced-pair">
                        <Field label="传输通道">
                          {(attrs) => (
                            <TightSelect
                              id={attrs.id}
                              name="preferred_transport"
                              label="传输通道"
                              value={editing.preferred_transport}
                              options={PREFERRED_TRANSPORT_OPTIONS}
                              onChange={(val) => {
                                const pref = val as 'auto' | 'acp' | 'cli' | 'http' | 'ws';
                                setEditing({
                                  ...editing,
                                  preferred_transport: pref,
                                  transport: pref === 'auto' ? editing.transport : pref,
                                });
                              }}
                            />
                          )}
                        </Field>
                        <Field label="模型参数旗标">
                          {(attrs) => (
                            <input
                              {...attrs}
                              className="rwb-harness-input"
                              value={editing.model_flag}
                              placeholder="--model 或 -m"
                              onChange={(e) => setEditing({ ...editing, model_flag: e.target.value })}
                            />
                          )}
                        </Field>
                      </div>
                      <Field label="ACP 命令（可选）">
                        {(attrs) => (
                          <input
                            {...attrs}
                            className="rwb-harness-input"
                            value={editing.acp_command}
                            placeholder="如 my-agent-acp"
                            onChange={(e) => setEditing({ ...editing, acp_command: e.target.value })}
                          />
                        )}
                      </Field>
                      <Field label="ACP 参数（每行一项）">
                        {(attrs) => (
                          <textarea
                            {...attrs}
                            className="rwb-harness-textarea rwb-harness-textarea--mono"
                            rows={2}
                            value={editing.acpArgsText}
                            placeholder="acp"
                            onChange={(e) => setEditing({ ...editing, acpArgsText: e.target.value })}
                          />
                        )}
                      </Field>
                      <Field label="命令参数模板（每行一项）">
                        {(attrs) => (
                          <textarea
                            {...attrs}
                            className="rwb-harness-textarea rwb-harness-textarea--mono"
                            rows={2}
                            value={editing.argsText}
                            placeholder={'-p\n{prompt}'}
                            onChange={(e) => setEditing({ ...editing, argsText: e.target.value })}
                          />
                        )}
                      </Field>
                    </div>
                  )}
                </div>
              </>
            )}
          </div>
        ) : null}
      </GlassModal>

      <GlassModal
        open={Boolean(modelEditing)}
        size="sm"
        title={modelEditing ? (modelEditing.isNew ? '添加自定义模型' : '编辑自定义模型') : ''}
        onClose={closeModelEditor}
        footer={
          modelEditing ? (
            <>
              <Button size="sm" variant="ghost" onClick={closeModelEditor}>
                取消
              </Button>
              <Button
                size="sm"
                variant="primary"
                pending={saving}
                disabled={!modelEditing.id.trim()}
                onClick={() => void handleSaveCustomModel()}
              >
                保存
              </Button>
            </>
          ) : undefined
        }
      >
        {modelEditing ? (
          <div className="rwb-harness-modal-form" data-custom-model-editor="">
            {modalError && <StatusBanner tone="danger">{modalError}</StatusBanner>}
            <Field label="模型 ID" required>
              {(attrs) => (
                <input
                  {...attrs}
                  className="rwb-harness-input"
                  value={modelEditing.id}
                  disabled={!modelEditing.isNew}
                  placeholder="如 deepseek-v4-pro"
                  onChange={(e) => setModelEditing({ ...modelEditing, id: e.target.value })}
                />
              )}
            </Field>
            <Field label="显示名称（可选）">
              {(attrs) => (
                <input
                  {...attrs}
                  className="rwb-harness-input"
                  value={modelEditing.label}
                  placeholder="留空则显示模型 ID"
                  onChange={(e) => setModelEditing({ ...modelEditing, label: e.target.value })}
                />
              )}
            </Field>
          </div>
        ) : null}
      </GlassModal>
    </div>
  );
}
