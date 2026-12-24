import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react';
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
import { ShellIcon } from './icons';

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
  executable_path?: string;
  resolved_command?: string;
  command?: string;
  args?: string[];
  input_mode?: 'arg' | 'stdin' | string;
  endpoint_url?: string;
  transport?: 'cli' | 'http' | 'ws' | string;
  default_model?: string;
  model?: string;
  models?: Array<string | { id?: string; name?: string }>;
  available_models?: Array<string | { id?: string; name?: string }>;
  custom_models?: string[];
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

interface HarnessDraft {
  isNew: boolean;
  id: string;
  name: string;
  kind: string;
  fingpt_supported: boolean;
  command: string;
  argsText: string;
  transport: 'cli' | 'http' | 'ws';
  endpoint_url: string;
  default_model: string;
  modelsText: string;
  model_flag: string;
  description: string;
  enabled: boolean;
}

const EXCLUDED_T3_RE = /t3[_ -]?code/i;

const STATUS_LABELS: Record<string, { label: string; tone: 'success' | 'warning' | 'danger' | 'neutral' }> = {
  ready: { label: '就绪', tone: 'success' },
  missing_binary: { label: '未安装', tone: 'warning' },
  not_installed: { label: '未安装', tone: 'warning' },
  needs_config: { label: '待配置', tone: 'warning' },
  unconfigured: { label: '待配置', tone: 'warning' },
  disabled: { label: '已停用', tone: 'neutral' },
  unreachable: { label: '不可用', tone: 'danger' },
  error: { label: '不可用', tone: 'danger' },
};

const TRANSPORT_OPTIONS: ReadonlyArray<readonly [string, string]> = [
  ['cli', '本地 CLI 命令'],
  ['http', 'HTTP / SSE 端点'],
  ['ws', 'WebSocket 端点'],
];

function statusInfo(item: ExternalHarnessSpec) {
  const key = String(item.status || '').toLowerCase();
  if (STATUS_LABELS[key]) return STATUS_LABELS[key];
  return item.available
    ? { label: '就绪', tone: 'success' as const }
    : { label: '未安装', tone: 'warning' as const };
}

function extractModelIds(item: ExternalHarnessSpec): string[] {
  const raw = [
    ...(Array.isArray(item.available_models) ? item.available_models : []),
    ...(Array.isArray(item.custom_models) ? item.custom_models : []),
    ...(Array.isArray(item.models) ? item.models : []),
    item.default_model || '',
    item.model || '',
  ];
  const seen = new Set<string>();
  const out: string[] = [];
  for (const entry of raw) {
    const id = String(typeof entry === 'string' ? entry : entry?.id || entry?.name || '').trim();
    if (!id || seen.has(id)) continue;
    seen.add(id);
    out.push(id);
  }
  return out;
}

function emptyCustomDraft(): HarnessDraft {
  return {
    isNew: true,
    id: '',
    name: '',
    kind: 'local_cli',
    fingpt_supported: true,
    command: '',
    argsText: '-p\n{prompt}',
    transport: 'cli',
    endpoint_url: '',
    default_model: '',
    modelsText: '',
    model_flag: '--model',
    description: '',
    enabled: true,
  };
}

function draftFromHarness(item: ExternalHarnessSpec): HarnessDraft {
  const transportRaw = String(item.transport || (item.endpoint_url ? 'http' : 'cli')).toLowerCase();
  const transport: 'cli' | 'http' | 'ws' =
    transportRaw === 'http' || transportRaw === 'ws' ? transportRaw : 'cli';
  return {
    isNew: false,
    id: item.id,
    name: item.name,
    kind: item.kind || 'local_cli',
    fingpt_supported: item.fingpt_supported !== false,
    command: item.command || '',
    argsText: Array.isArray(item.args) ? item.args.join('\n') : '',
    transport,
    endpoint_url: item.endpoint_url || '',
    default_model: item.default_model || item.model || '',
    modelsText: extractModelIds(item).join(', '),
    model_flag: item.model_flag ?? '--model',
    description: item.description || '',
    enabled: item.enabled !== false,
  };
}

function parseModelsInput(text: string, defaultModel: string): string[] {
  const raw = text
    .split(/[\n,，]+/)
    .map((s) => s.trim())
    .filter(Boolean);
  if (defaultModel.trim() && !raw.includes(defaultModel.trim())) {
    raw.unshift(defaultModel.trim());
  }
  return Array.from(new Set(raw));
}

function emitHarnessesUpdated() {
  if (typeof window !== 'undefined' && typeof window.dispatchEvent === 'function') {
    window.dispatchEvent(new CustomEvent('rwb:harnesses-updated'));
  }
}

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
  const doFetch = fetcher || globalThis.fetch.bind(globalThis);
  const [allowed, setAllowed] = useState<boolean | null>(null);
  const [items, setItems] = useState<ExternalHarnessSpec[]>([]);
  const [preference, setPreference] = useState<ExternalHarnessPreference | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [modalError, setModalError] = useState('');
  const [busyId, setBusyId] = useState('');
  const [probes, setProbes] = useState<Record<string, ExternalHarnessProbe>>({});
  const [editing, setEditing] = useState<HarnessDraft | null>(null);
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
      const res = await doFetch(`${api}${path}`, {
        credentials: 'same-origin',
        cache: 'no-store',
        ...init,
        headers: { ...headers, ...(init?.headers as Record<string, string> | undefined) },
      });
      const data = (await res.json().catch(() => ({}))) as T;
      return { status: res.status, ok: res.ok, data };
    },
    [api, doFetch],
  );

  const load = useCallback(
    async (silent = false) => {
      if (silent) setRefreshing(true);
      else setLoading(true);
      setError('');
      try {
        const { status, ok, data } = await requestJson<
          ExternalHarnessesResponse & { error?: { code?: string; message?: string } }
        >('/harnesses?scope=all&include_disabled=true');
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
        onHarnessesChange?.(data);
      } catch (err) {
        setError((err as Error).message || '读取外部 Agent 失败');
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [onHarnessesChange, requestJson],
  );

  useEffect(() => {
    void load(false);
  }, [load]);

  const visibleItems = useMemo(() => {
    const seen = new Set<string>();
    const list: ExternalHarnessSpec[] = [];
    for (const item of items) {
      if (!item?.id || seen.has(item.id)) continue;
      if (EXCLUDED_T3_RE.test(`${item.id} ${item.name} ${item.command || ''}`)) continue;
      seen.add(item.id);
      list.push(item);
    }
    return list.sort((a, b) => Number(b.fingpt_supported !== false) - Number(a.fingpt_supported !== false));
  }, [items]);

  const effectiveDefaultId = preference?.effective_harness_id || preference?.harness_id || '';

  const closeEditor = useCallback(() => {
    setEditing(null);
    setModalError('');
  }, []);

  async function handleProbe(item: ExternalHarnessSpec) {
    setBusyId(item.id);
    setError('');
    try {
      const { ok, status, data } = await requestJson<
        {
          item?: ExternalHarnessSpec;
          harness?: ExternalHarnessSpec;
          probe?: ExternalHarnessProbe;
          error?: { message?: string };
        } & ExternalHarnessProbe
      >(`/harnesses/${encodeURIComponent(item.id)}/probe`, {
        method: 'POST',
        body: JSON.stringify({}),
      });
      if (!ok) throw new Error(data?.error?.message || `探测失败（HTTP ${status}）`);
      const probeResult: ExternalHarnessProbe = data.probe || {
        harness_id: item.id,
        status: data.status || (data.available ? 'ready' : 'not_installed'),
        available: Boolean(data.available),
        resolved_command: data.resolved_command,
        version: data.version,
        latency_ms: data.latency_ms,
        message: data.message,
      };
      setProbes((prev) => ({ ...prev, [item.id]: probeResult }));
      const updatedSpec = data.item || data.harness;
      if (updatedSpec) {
        setItems((prev) => prev.map((it) => (it.id === item.id ? { ...it, ...updatedSpec } : it)));
      } else {
        setItems((prev) =>
          prev.map((it) =>
            it.id === item.id
              ? {
                  ...it,
                  available: probeResult.available,
                  status: probeResult.status,
                  executable_path: probeResult.resolved_command || it.executable_path,
                  resolved_command: probeResult.resolved_command || it.resolved_command,
                  last_probe: probeResult,
                }
              : it,
          ),
        );
      }
      emitHarnessesUpdated();
      notifyToast(probeResult.message || `${item.name}：${probeResult.available ? '已就绪' : '未就绪'}`, {
        tone: probeResult.available ? 'success' : 'warning',
      });
    } catch (err) {
      notifyToast((err as Error).message || '探测失败', { tone: 'error' });
    } finally {
      setBusyId('');
    }
  }

  async function handleSetDefault(item: ExternalHarnessSpec) {
    setBusyId(item.id);
    setError('');
    try {
      const model = item.default_model || item.model || extractModelIds(item)[0] || undefined;
      const { ok, status, data } = await requestJson<ExternalHarnessPreference & { error?: { message?: string } }>(
        '/harnesses/preference',
        {
          method: 'PUT',
          body: JSON.stringify({ harness_id: item.id, model }),
        },
      );
      if (!ok) throw new Error(data?.error?.message || `设置默认失败（HTTP ${status}）`);
      setPreference(data);
      emitHarnessesUpdated();
      notifyToast(`已将「${item.name}」设为 FinGPT 默认底座`, { tone: 'success' });
    } catch (err) {
      notifyToast((err as Error).message || '设置默认失败', { tone: 'error' });
    } finally {
      setBusyId('');
    }
  }

  async function handleSave() {
    if (!editing) return;
    setSaving(true);
    setModalError('');
    try {
      const args = editing.argsText
        .split('\n')
        .map((line) => line.trim())
        .filter(Boolean);
      const models = parseModelsInput(editing.modelsText, editing.default_model);
      const isCliOrDsh = editing.isNew || editing.kind === 'local_cli' || editing.kind === 'external_dsh' || editing.id === 'builtin-external-dsh';
      const payload: Record<string, unknown> = {
        name: editing.name.trim(),
        ...(editing.isNew ? { kind: editing.kind } : {}),
        ...(isCliOrDsh ? { command: editing.command.trim(), args, transport: editing.transport, endpoint_url: editing.endpoint_url.trim(), model_flag: editing.model_flag.trim() } : {}),
        default_model: editing.default_model.trim(),
        model: editing.default_model.trim(),
        models,
        available_models: models,
        custom_models: models,
        description: editing.description.trim(),
        enabled: editing.enabled,
        fingpt_supported: editing.fingpt_supported,
      };
      const path = editing.isNew ? '/harnesses' : `/harnesses/${encodeURIComponent(editing.id)}`;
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
      if (Array.isArray(data.items)) {
        setItems(data.items);
      } else if (savedItem) {
        setItems((prev) =>
          editing.isNew ? [...prev, savedItem] : prev.map((it) => (it.id === savedItem.id ? { ...it, ...savedItem } : it)),
        );
      } else {
        await load(true);
      }
      if (data.preference) setPreference(data.preference);
      closeEditor();
      emitHarnessesUpdated();
      notifyToast(`已保存「${savedItem?.name || editing.name}」`, { tone: 'success' });
    } catch (err) {
      setModalError((err as Error).message || '保存配置失败');
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete(item: ExternalHarnessSpec) {
    setBusyId(item.id);
    setError('');
    try {
      const { ok, status, data } = await requestJson<
        ExternalHarnessesResponse & { deleted?: string; error?: { message?: string } }
      >(`/harnesses/${encodeURIComponent(item.id)}`, { method: 'DELETE' });
      if (!ok) throw new Error(data?.error?.message || `删除失败（HTTP ${status}）`);
      if (Array.isArray(data.items)) setItems(data.items);
      else setItems((prev) => prev.filter((it) => it.id !== item.id));
      if (data.preference) setPreference(data.preference);
      emitHarnessesUpdated();
      notifyToast(`已移除自定义 CLI「${item.name}」`, { tone: 'info' });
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

  const isExternalDsh =
    editing !== null && (editing.id === 'builtin-external-dsh' || editing.kind === 'external_dsh');
  const showCliFields =
    editing !== null && (editing.isNew || isExternalDsh || editing.kind === 'local_cli');

  return (
    <div className="rwb-sp-group" data-external-harnesses-settings="">
      <div className="rwb-sp-group-header">
        <h2 className="rwb-sp-group-title">外部 Agent 与 Harness 底座</h2>
        <div className="rwb-action-row">
          <RefreshButton loading={refreshing} aria-label="重新扫描外部 Agent" onClick={() => void load(true)} />
          <Button
            size="sm"
            variant="primary"
            onClick={() => {
              setModalError('');
              setEditing(emptyCustomDraft());
            }}
          >
            <ShellIcon name="plus" />
            <span>自定义 CLI</span>
          </Button>
        </div>
      </div>
      <span className="rwb-sp-row-desc">
        统一管理 FinGPT 与报告工作流共享的外部 CLI / 端点；标记「仅报告」的桌面应用不暴露于 FinGPT。
      </span>

      {error && <StatusBanner tone="danger">{error}</StatusBanner>}

      <div className="rwb-sp-card" data-harness-list="">
        {loading && !visibleItems.length ? (
          <StateView variant="loading" layout="detail" title="正在扫描外部 Agent…" />
        ) : !visibleItems.length ? (
          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-desc">未发现可用的外部 Agent，可点击右上角添加自定义 CLI。</span>
            </div>
          </div>
        ) : (
          visibleItems.map((item) => {
            const st = statusInfo(item);
            const fingptOk = item.fingpt_supported !== false;
            const isDefault = fingptOk && item.id === effectiveDefaultId;
            const probe = probes[item.id] || item.last_probe || null;
            const models = extractModelIds(item);
            const location = item.endpoint_url || item.executable_path || item.resolved_command || item.command || '';
            const detailParts = [
              item.default_model || item.model ? `默认模型 ${item.default_model || item.model}` : '',
              models.length > 0 ? `${models.length} 个模型` : '',
              location,
              probe?.version ? `v${probe.version.replace(/^v/i, '')}` : '',
              probe?.message && !probe.version ? probe.message : '',
            ].filter(Boolean);
            const detailText = detailParts.join(' · ') || item.status_label || item.description || '';

            return (
              <div key={item.id} className="rwb-sp-row" data-harness-row={item.id}>
                <div className="rwb-sp-row-copy">
                  <div className="rwb-action-row">
                    <span className="rwb-sp-row-title">{item.name}</span>
                    <Badge size="sm" tone="neutral" data-harness-scope={fingptOk ? 'fingpt' : 'reports'}>
                      {fingptOk ? 'FinGPT · 报告' : '仅报告'}
                    </Badge>
                    <Badge
                      size="sm"
                      tone={st.tone}
                      data-harness-status={item.status || (item.available ? 'ready' : 'not_installed')}
                    >
                      {st.label}
                    </Badge>
                    {isDefault && (
                      <Badge size="sm" tone="info">
                        FinGPT 默认
                      </Badge>
                    )}
                  </div>
                  {detailText && (
                    <span className="rwb-sp-row-desc" data-tooltip={detailText}>
                      {detailText}
                    </span>
                  )}
                </div>
                <div className="rwb-sp-row-control rwb-action-row">
                  <Button
                    size="sm"
                    variant="ghost"
                    pending={busyId === item.id}
                    aria-label={`探测 ${item.name}`}
                    data-tooltip="探测"
                    onClick={() => void handleProbe(item)}
                  >
                    <ShellIcon name="share" />
                  </Button>
                  {fingptOk && !isDefault && (
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={busyId === item.id}
                      onClick={() => void handleSetDefault(item)}
                    >
                      设为 FinGPT 默认
                    </Button>
                  )}
                  <Button
                    size="sm"
                    variant="ghost"
                    aria-label={`配置 ${item.name}`}
                    data-tooltip="配置"
                    onClick={() => {
                      setModalError('');
                      setEditing(draftFromHarness(item));
                    }}
                  >
                    <ShellIcon name="edit" />
                  </Button>
                  {!item.builtin && (
                    <Button
                      size="sm"
                      variant="danger"
                      aria-label={`删除 ${item.name}`}
                      data-tooltip="删除"
                      disabled={busyId === item.id}
                      onClick={() => void handleDelete(item)}
                    >
                      <ShellIcon name="trash" />
                    </Button>
                  )}
                </div>
              </div>
            );
          })
        )}
      </div>

      <GlassModal
        open={Boolean(editing)}
        size="md"
        title={editing ? (editing.isNew ? '添加自定义 CLI' : `配置 · ${editing.name}`) : ''}
        onClose={closeEditor}
        footer={
          editing ? (
            <>
              <Button size="sm" variant="ghost" onClick={closeEditor}>
                取消
              </Button>
              <Button
                size="sm"
                variant="primary"
                pending={saving}
                disabled={!editing.name.trim() || (editing.isNew && !editing.command.trim())}
                onClick={() => void handleSave()}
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

            <div className="rwb-report-form-grid">
              <Field label="名称" required>
                {(attrs) => (
                  <input
                    {...attrs}
                    className="rwb-harness-input"
                    value={editing.name}
                    disabled={!editing.isNew}
                    placeholder="如 OpenCode CLI"
                    onChange={(e) => setEditing({ ...editing, name: e.target.value })}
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
            </div>

            <Field label="可选模型列表（逗号或换行分隔）">
              {(attrs) => (
                <textarea
                  {...attrs}
                  className="rwb-harness-textarea"
                  rows={2}
                  value={editing.modelsText}
                  placeholder="留空使用自动发现模型或跟随 CLI 默认"
                  onChange={(e) => setEditing({ ...editing, modelsText: e.target.value })}
                />
              )}
            </Field>

            {isExternalDsh && (
              <div className="rwb-report-form-grid">
                <Field label="连接方式">
                  {(attrs) => (
                    <TightSelect
                      id={attrs.id}
                      name="transport"
                      label="连接方式"
                      value={editing.transport}
                      options={TRANSPORT_OPTIONS}
                      onChange={(val) =>
                        setEditing({ ...editing, transport: val as 'cli' | 'http' | 'ws' })
                      }
                    />
                  )}
                </Field>
                <Field label="外部 DSH 端点 URL">
                  {(attrs) => (
                    <input
                      {...attrs}
                      className="rwb-harness-input"
                      value={editing.endpoint_url}
                      placeholder="http://127.0.0.1:4096"
                      onChange={(e) => setEditing({ ...editing, endpoint_url: e.target.value })}
                    />
                  )}
                </Field>
              </div>
            )}

            {showCliFields && (
              <div className="rwb-report-form-grid">
                <Field label="CLI 命令" required={editing.isNew}>
                  {(attrs) => (
                    <input
                      {...attrs}
                      className="rwb-harness-input"
                      value={editing.command}
                      placeholder="如 codex、claude、agy 或 /opt/homebrew/bin/dsh"
                      onChange={(e) => setEditing({ ...editing, command: e.target.value })}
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
            )}

            {(editing.isNew || isExternalDsh) && (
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
            )}

            <div className="rwb-sp-row">
              <div className="rwb-sp-row-copy">
                <div className="rwb-sp-row-title">启用该 Agent</div>
              </div>
              <div className="rwb-sp-row-control">
                <ToggleSwitch
                  label=""
                  aria-label="启用该 Agent"
                  checked={editing.enabled}
                  onChange={(e) => setEditing({ ...editing, enabled: e.target.checked })}
                />
              </div>
            </div>
          </div>
        ) : null}
      </GlassModal>
    </div>
  );
}
