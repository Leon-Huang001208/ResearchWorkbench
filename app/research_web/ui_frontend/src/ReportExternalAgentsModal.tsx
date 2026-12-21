import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import {
  Badge,
  Button,
  Field,
  GlassModal,
  SecretInput,
  StatusBanner,
  Tabs,
  TightSelect,
  ToggleSwitch,
  notifyToast,
} from './components';
import { ShellIcon } from './icons';
import {
  deleteExternalAgent,
  fetchExternalAgents,
  probeExternalAgent,
  saveExternalAgent,
  setDefaultExternalAgent,
  type AgentProbeResult,
  type ExternalAgentKind,
  type ExternalAgentProfile,
  type ExternalAgentsResponse,
} from './report-editor-api';

const KIND_LABELS: Record<ExternalAgentKind, string> = {
  local_cli: 'CLI',
  desktop_app: '桌面 App',
  openai_compatible: 'API',
  webhook: 'Webhook',
  mcp: 'MCP',
};

const INPUT_MODE_OPTIONS: ReadonlyArray<[string, string]> = [
  ['arg', '参数 ({prompt})'],
  ['stdin', '标准输入 (stdin)'],
];

interface DraftForm {
  id: string;
  name: string;
  kind: ExternalAgentKind;
  description: string;
  command: string;
  argsText: string;
  input_mode: 'arg' | 'stdin';
  app_path: string;
  url_scheme: string;
  mcp_config_path: string;
  model: string;
  model_flag: string;
  working_dir: string;
  url: string;
  base_url: string;
  api_key_env: string;
  api_key: string;
  auth_env: string;
  auth_token: string;
  system_prompt: string;
  timeout_seconds: string;
  enabled: boolean;
  set_default: boolean;
}

function emptyDraft(kind: ExternalAgentKind = 'local_cli'): DraftForm {
  return {
    id: '',
    name: '',
    kind,
    description: '',
    command: '',
    argsText: kind === 'local_cli' ? '-p\n{prompt}' : '',
    input_mode: 'arg',
    app_path: kind === 'desktop_app' ? '/Applications/' : '',
    url_scheme: '',
    mcp_config_path: '',
    model: '',
    model_flag: '--model',
    working_dir: '',
    url: '',
    base_url: kind === 'openai_compatible' ? 'https://api.openai.com/v1' : '',
    api_key_env: '',
    api_key: '',
    auth_env: '',
    auth_token: '',
    system_prompt: '',
    timeout_seconds: '120',
    enabled: true,
    set_default: false,
  };
}

function draftFromProfile(item: ExternalAgentProfile): DraftForm {
  return {
    id: item.id,
    name: item.name,
    kind: item.kind,
    description: item.description || '',
    command: item.command || '',
    argsText: (item.args || []).join('\n'),
    input_mode: item.input_mode || 'arg',
    app_path: item.app_path || '',
    url_scheme: item.url_scheme || '',
    mcp_config_path: item.mcp_config_path || '',
    model: item.model || '',
    model_flag: item.model_flag ?? '--model',
    working_dir: item.working_dir || '',
    url: item.url || '',
    base_url: item.base_url || '',
    api_key_env: item.api_key_env || '',
    api_key: '',
    auth_env: item.auth_env || '',
    auth_token: '',
    system_prompt: item.system_prompt || '',
    timeout_seconds: String(item.timeout_seconds || 120),
    enabled: item.enabled !== false,
    set_default: false,
  };
}

function buildMcpSnippet(name: string): string {
  const origin = typeof window !== 'undefined' ? window.location.origin : 'http://127.0.0.1:8088';
  return JSON.stringify(
    {
      mcpServers: {
        'research-workbench': {
          url: `${origin}/mcp/harness`,
          headers: { Authorization: 'Bearer <个人 PAT>' },
          note: `${name} MCP`,
        },
      },
    },
    null,
    2,
  );
}

type CategoryFilter = 'all' | 'local_cli' | 'desktop_app' | 'api';

export function ExternalAgentsManager({
  api,
  workflowId = '',
  onChanged,
  onModalChrome,
}: {
  api: string;
  workflowId?: string;
  onChanged?: (data: ExternalAgentsResponse) => void;
  onModalChrome?: (chrome: { title: string; footer?: ReactNode }) => void;
}) {
  const [data, setData] = useState<ExternalAgentsResponse>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [busyId, setBusyId] = useState('');
  const [probes, setProbes] = useState<Record<string, AgentProbeResult>>({});
  const [editing, setEditing] = useState<DraftForm | null>(null);
  const [saving, setSaving] = useState(false);
  const [category, setCategory] = useState<CategoryFilter>('all');
  const [advOpen, setAdvOpen] = useState(false);

  useEffect(() => {
    setAdvOpen(false);
  }, [editing?.id, editing?.kind]);

  const onChangedRef = useRef(onChanged);
  onChangedRef.current = onChanged;

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const res = await fetchExternalAgents(api, workflowId);
      setData(res);
      onChangedRef.current?.(res);
    } catch (err) {
      setError((err as Error).message || '读取外部 Agent 列表失败');
    } finally {
      setLoading(false);
    }
  }, [api, workflowId]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleSave = useCallback(async () => {
    if (!editing) return;
    setSaving(true);
    setError('');
    try {
      const args = editing.argsText
        .split('\n')
        .map((line) => line.trim())
        .filter(Boolean);
      const payload: Record<string, unknown> = {
        id: editing.id,
        name: editing.name.trim(),
        kind: editing.kind,
        description: editing.description.trim(),
        command: editing.command.trim(),
        args,
        input_mode: editing.input_mode,
        app_path: editing.app_path.trim(),
        url_scheme: editing.url_scheme.trim(),
        mcp_config_path: editing.mcp_config_path.trim(),
        model: editing.model.trim(),
        model_flag: editing.model_flag.trim(),
        working_dir: editing.working_dir.trim(),
        url: editing.url.trim(),
        base_url: editing.base_url.trim(),
        api_key_env: editing.api_key_env.trim(),
        auth_env: editing.auth_env.trim(),
        system_prompt: editing.system_prompt.trim(),
        timeout_seconds: Math.max(10, Math.min(600, Number(editing.timeout_seconds) || 120)),
        enabled: editing.enabled,
        set_default: editing.set_default,
      };
      if (editing.api_key.trim()) payload.api_key = editing.api_key.trim();
      if (editing.auth_token.trim()) payload.auth_token = editing.auth_token.trim();

      const res = await saveExternalAgent(api, payload);
      setData(res);
      onChanged?.(res);
      setEditing(null);
      notifyToast(`已保存「${res.agent.name}」`, { tone: 'success' });
    } catch (err) {
      setError((err as Error).message || '保存失败');
    } finally {
      setSaving(false);
    }
  }, [api, editing, onChanged]);

  useEffect(() => {
    if (!onModalChrome) return;
    if (!editing) {
      onModalChrome({ title: '外部 Agent', footer: undefined });
      return;
    }
    onModalChrome({
      title: editing.id ? `编辑 · ${editing.name}` : '添加外部 Agent',
      footer: (
        <>
          <Button
            size="sm"
            variant="ghost"
            onClick={() => {
              setEditing(null);
              setError('');
            }}
          >
            取消
          </Button>
          <Button
            size="sm"
            variant="primary"
            pending={saving}
            disabled={!editing.name.trim()}
            onClick={() => void handleSave()}
          >
            保存
          </Button>
        </>
      ),
    });
  }, [editing, saving, handleSave, onModalChrome]);

  async function handleProbe(agentId: string) {
    setBusyId(agentId);
    try {
      const res = await probeExternalAgent(api, agentId);
      setProbes((prev) => ({ ...prev, [agentId]: res }));
      notifyToast(res.message, { tone: res.available ? 'success' : 'warning' });
    } catch (err) {
      notifyToast((err as Error).message || '探测失败', { tone: 'error' });
    } finally {
      setBusyId('');
    }
  }

  async function handleSetDefault(agentId: string) {
    setBusyId(agentId);
    try {
      const res = await setDefaultExternalAgent(api, agentId, workflowId);
      setData(res);
      onChanged?.(res);
      notifyToast(workflowId ? '已设为本项目默认' : '已设为默认', { tone: 'success' });
    } catch (err) {
      notifyToast((err as Error).message || '设置默认失败', { tone: 'error' });
    } finally {
      setBusyId('');
    }
  }

  async function handleDelete(item: ExternalAgentProfile) {
    setBusyId(item.id);
    try {
      const res = await deleteExternalAgent(api, item.id);
      setData(res);
      onChanged?.(res);
      notifyToast(`已移除「${item.name}」`, { tone: 'info' });
    } catch (err) {
      notifyToast((err as Error).message || '删除失败', { tone: 'error' });
    } finally {
      setBusyId('');
    }
  }

  const effectiveDefault = data?.effective_default_agent_id || '';
  const filteredItems = useMemo(() => {
    const items = data?.items || [];
    if (category === 'all') return items;
    if (category === 'api') {
      return items.filter((it) => it.kind === 'openai_compatible' || it.kind === 'webhook');
    }
    return items.filter((it) => it.kind === category);
  }, [data, category]);

  if (editing) {
    return (
      <div className="rwb-stack-sm rwb-re-agent-editor" data-external-agents-manager="">
        <div className="rwb-re-agent-bar">
          {!editing.id ? (
            <Tabs
              label="接入方式"
              gliding
              value={editing.kind}
              items={[
                { value: 'local_cli', label: 'CLI' },
                { value: 'desktop_app', label: '桌面 App' },
                { value: 'openai_compatible', label: 'API' },
                { value: 'webhook', label: 'Webhook' },
              ]}
              onChange={(val) => setEditing(emptyDraft(val as ExternalAgentKind))}
            />
          ) : (
            <Badge size="sm" tone="neutral">
              {KIND_LABELS[editing.kind]}
            </Badge>
          )}
          <div className="rwb-action-row">
            {editing.kind === 'desktop_app' && (
              <Button
                size="sm"
                variant="ghost"
                data-tooltip="复制 MCP 配置"
                onClick={() => {
                  navigator.clipboard?.writeText(buildMcpSnippet(editing.name || '桌面应用')).catch(() => {});
                  notifyToast('已复制 MCP 配置', { tone: 'success' });
                }}
              >
                <ShellIcon name="copy" />
                <span>MCP</span>
              </Button>
            )}
            <Button
              size="sm"
              variant="ghost"
              onClick={() => {
                setEditing(null);
                setError('');
              }}
            >
              <ShellIcon name="arrowLeft" />
              <span>列表</span>
            </Button>
          </div>
        </div>

        {error && <StatusBanner tone="danger">{error}</StatusBanner>}

        <div className="rwb-report-form-grid">
          <Field label="名称" required>
            {(attrs) => (
              <input
                {...attrs}
                value={editing.name}
                placeholder="如 Gemini CLI"
                onChange={(e) => setEditing({ ...editing, name: e.target.value })}
              />
            )}
          </Field>

          {editing.kind === 'local_cli' && (
            <Field label="命令" required>
              {(attrs) => (
                <input
                  {...attrs}
                  value={editing.command}
                  placeholder="如 claude / 绝对路径"
                  onChange={(e) => setEditing({ ...editing, command: e.target.value })}
                />
              )}
            </Field>
          )}

          {editing.kind === 'desktop_app' && (
            <Field label="应用路径" required>
              {(attrs) => (
                <input
                  {...attrs}
                  value={editing.app_path}
                  placeholder="/Applications/WorkBuddy.app"
                  onChange={(e) => setEditing({ ...editing, app_path: e.target.value })}
                />
              )}
            </Field>
          )}

          {editing.kind === 'openai_compatible' && (
            <Field label="模型" required>
              {(attrs) => (
                <input
                  {...attrs}
                  value={editing.model}
                  placeholder="如 deepseek-chat"
                  onChange={(e) => setEditing({ ...editing, model: e.target.value })}
                />
              )}
            </Field>
          )}

          {editing.kind === 'webhook' && (
            <Field label="URL" required>
              {(attrs) => (
                <input
                  {...attrs}
                  value={editing.url}
                  placeholder="https://…/report-edit"
                  onChange={(e) => setEditing({ ...editing, url: e.target.value })}
                />
              )}
            </Field>
          )}
        </div>

        {editing.kind === 'openai_compatible' && (
          <div className="rwb-report-form-grid">
            <Field label="Base URL" required>
              {(attrs) => (
                <input
                  {...attrs}
                  value={editing.base_url}
                  placeholder="https://api.openai.com/v1"
                  onChange={(e) => setEditing({ ...editing, base_url: e.target.value })}
                />
              )}
            </Field>
            <Field label="API Key">
              {(attrs) => (
                <SecretInput
                  {...attrs}
                  value={editing.api_key}
                  placeholder="可选 · 本机加密"
                  onChange={(e) => setEditing({ ...editing, api_key: e.target.value })}
                />
              )}
            </Field>
          </div>
        )}

        <div className="rwb-sp-row">
          <div className="rwb-sp-row-copy">
            <span className="rwb-sp-row-title">启用该 Agent</span>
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

        <div className="rwb-re-adv-section">
          <button
            type="button"
            className="rwb-re-adv-toggle"
            aria-expanded={advOpen}
            onClick={() => setAdvOpen((v) => !v)}
          >
            <span>高级参数</span>
            <ShellIcon name={advOpen ? 'chevronUp' : 'chevronDown'} />
          </button>

          {advOpen && (
            <div className="rwb-stack-sm rwb-re-details-body">
              {editing.kind === 'local_cli' && (
                <>
                  <div className="rwb-report-form-grid">
                    <Field label="指定模型">
                      {(attrs) => (
                        <input
                          {...attrs}
                          value={editing.model}
                          placeholder="留空沿用默认"
                          onChange={(e) => setEditing({ ...editing, model: e.target.value })}
                        />
                      )}
                    </Field>
                    <Field label="模型旗标">
                      {(attrs) => (
                        <input
                          {...attrs}
                          value={editing.model_flag}
                          placeholder="--model"
                          onChange={(e) => setEditing({ ...editing, model_flag: e.target.value })}
                        />
                      )}
                    </Field>
                  </div>
                  <div className="rwb-report-form-grid">
                    <Field label="传参方式">
                      {(attrs) => (
                        <TightSelect
                          id={attrs.id}
                          name="input_mode"
                          label="传参方式"
                          value={editing.input_mode}
                          options={INPUT_MODE_OPTIONS}
                          onChange={(val) =>
                            setEditing({ ...editing, input_mode: val as 'arg' | 'stdin' })
                          }
                        />
                      )}
                    </Field>
                    <Field label="超时 (s)">
                      {(attrs) => (
                        <input
                          {...attrs}
                          type="number"
                          value={editing.timeout_seconds}
                          onChange={(e) =>
                            setEditing({ ...editing, timeout_seconds: e.target.value })
                          }
                        />
                      )}
                    </Field>
                  </div>
                  <Field label="参数模板（每行一项）">
                    {(attrs) => (
                      <textarea
                        {...attrs}
                        className="rwb-re-mono-area"
                        rows={2}
                        value={editing.argsText}
                        placeholder={'-p\n{prompt}'}
                        onChange={(e) => setEditing({ ...editing, argsText: e.target.value })}
                      />
                    )}
                  </Field>
                </>
              )}

              {editing.kind === 'desktop_app' && (
                <div className="rwb-report-form-grid">
                  <Field label="URL Scheme">
                    {(attrs) => (
                      <input
                        {...attrs}
                        value={editing.url_scheme}
                        placeholder="workbuddy://"
                        onChange={(e) => setEditing({ ...editing, url_scheme: e.target.value })}
                      />
                    )}
                  </Field>
                  <Field label="MCP 配置路径">
                    {(attrs) => (
                      <input
                        {...attrs}
                        value={editing.mcp_config_path}
                        placeholder="~/.workbuddy/mcp.json"
                        onChange={(e) =>
                          setEditing({ ...editing, mcp_config_path: e.target.value })
                        }
                      />
                    )}
                  </Field>
                </div>
              )}

              {editing.kind === 'openai_compatible' && (
                <div className="rwb-report-form-grid">
                  <Field label="Key 环境变量">
                    {(attrs) => (
                      <input
                        {...attrs}
                        value={editing.api_key_env}
                        placeholder="OPENAI_API_KEY"
                        onChange={(e) => setEditing({ ...editing, api_key_env: e.target.value })}
                      />
                    )}
                  </Field>
                  <Field label="超时 (s)">
                    {(attrs) => (
                      <input
                        {...attrs}
                        type="number"
                        value={editing.timeout_seconds}
                        onChange={(e) =>
                          setEditing({ ...editing, timeout_seconds: e.target.value })
                        }
                      />
                    )}
                  </Field>
                </div>
              )}

              {editing.kind === 'webhook' && (
                <>
                  <div className="rwb-report-form-grid">
                    <Field label="Bearer Token">
                      {(attrs) => (
                        <SecretInput
                          {...attrs}
                          value={editing.auth_token}
                          placeholder="可选"
                          onChange={(e) => setEditing({ ...editing, auth_token: e.target.value })}
                        />
                      )}
                    </Field>
                    <Field label="Token 环境变量">
                      {(attrs) => (
                        <input
                          {...attrs}
                          value={editing.auth_env}
                          placeholder="MY_AGENT_TOKEN"
                          onChange={(e) => setEditing({ ...editing, auth_env: e.target.value })}
                        />
                      )}
                    </Field>
                  </div>
                  <Field label="超时 (s)">
                    {(attrs) => (
                      <input
                        {...attrs}
                        type="number"
                        value={editing.timeout_seconds}
                        onChange={(e) =>
                          setEditing({ ...editing, timeout_seconds: e.target.value })
                        }
                      />
                    )}
                  </Field>
                </>
              )}

              <Field label="备注">
                {(attrs) => (
                  <input
                    {...attrs}
                    value={editing.description}
                    placeholder="可选"
                    onChange={(e) => setEditing({ ...editing, description: e.target.value })}
                  />
                )}
              </Field>
            </div>
          )}
        </div>

        {!onModalChrome && (
          <div className="rwb-card-footer">
            <Button
              size="sm"
              variant="ghost"
              onClick={() => {
                setEditing(null);
                setError('');
              }}
            >
              取消
            </Button>
            <Button
              size="sm"
              variant="primary"
              pending={saving}
              disabled={!editing.name.trim()}
              onClick={() => void handleSave()}
            >
              保存
            </Button>
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="rwb-stack-sm" data-external-agents-manager="">
      <div className="rwb-re-agent-bar">
        <Tabs
          label="Agent 分类"
          gliding
          value={category}
          items={[
            { value: 'all', label: `全部 ${data?.items.length ?? ''}`.trim() },
            { value: 'local_cli', label: 'CLI' },
            { value: 'desktop_app', label: '桌面 App' },
            { value: 'api', label: 'API' },
          ]}
          onChange={(val) => setCategory(val as CategoryFilter)}
        />
        <Button size="sm" variant="primary" onClick={() => setEditing(emptyDraft('local_cli'))}>
          <ShellIcon name="plus" />
          <span>添加</span>
        </Button>
      </div>

      {error && <StatusBanner tone="danger">{error}</StatusBanner>}

      <div className="rwb-re-agent-list">
        {loading && !data ? (
          <p className="rwb-muted-sm">正在扫描…</p>
        ) : (
          filteredItems.map((item) => {
            const isDefault = item.id === effectiveDefault;
            const probe = probes[item.id];
            const subtext = probe
              ? `${probe.message}${probe.version ? ` · ${probe.version}` : ''}`
              : item.status_label;
            return (
              <div key={item.id} className="rwb-re-agent-row">
                <div className="rwb-re-agent-meta">
                  <div className="rwb-action-row">
                    <strong>{item.name}</strong>
                    <Badge size="sm" tone="neutral">
                      {KIND_LABELS[item.kind]}
                    </Badge>
                    <Badge size="sm" tone={item.available ? 'success' : 'warning'}>
                      {item.available ? '就绪' : '待配置'}
                    </Badge>
                    {isDefault && (
                      <Badge size="sm" tone="info">
                        默认
                      </Badge>
                    )}
                  </div>
                  <small className="rwb-muted-sm" data-tooltip={subtext}>
                    {subtext}
                  </small>
                </div>
                <div className="rwb-action-row">
                  {item.kind === 'desktop_app' && (
                    <Button
                      size="sm"
                      variant="ghost"
                      aria-label={`复制 ${item.name} MCP 配置`}
                      data-tooltip="复制 MCP 配置"
                      onClick={() => {
                        navigator.clipboard?.writeText(buildMcpSnippet(item.name)).catch(() => {});
                        notifyToast(`已复制 ${item.name} 的 MCP 配置`, { tone: 'success' });
                      }}
                    >
                      <ShellIcon name="copy" />
                    </Button>
                  )}
                  <Button
                    size="sm"
                    variant="ghost"
                    pending={busyId === item.id}
                    aria-label={`测试 ${item.name}`}
                    data-tooltip="测试"
                    onClick={() => void handleProbe(item.id)}
                  >
                    <ShellIcon name="share" />
                  </Button>
                  {!isDefault && item.available && (
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={busyId === item.id}
                      onClick={() => void handleSetDefault(item.id)}
                    >
                      默认
                    </Button>
                  )}
                  <Button
                    size="sm"
                    variant="ghost"
                    aria-label={`编辑 ${item.name}`}
                    data-tooltip="编辑"
                    onClick={() => setEditing(draftFromProfile(item))}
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
    </div>
  );
}

export function ReportExternalAgentsModal({
  open,
  api,
  workflowId = '',
  onClose,
  onChanged,
}: {
  open: boolean;
  api: string;
  workflowId?: string;
  onClose: () => void;
  onChanged?: (data: ExternalAgentsResponse) => void;
}) {
  const [chrome, setChrome] = useState<{ title: string; footer?: ReactNode }>({
    title: '外部 Agent',
  });
  return (
    <GlassModal open={open} title={chrome.title} footer={chrome.footer} size="md" onClose={onClose}>
      {open ? (
        <ExternalAgentsManager
          api={api}
          workflowId={workflowId}
          onChanged={onChanged}
          onModalChrome={setChrome}
        />
      ) : null}
    </GlassModal>
  );
}
