import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Badge,
  Button,
  Field,
  GlassCard,
  RefreshButton,
  SecretInput,
  Select,
  StatusBanner,
  ToggleSwitch,
} from '../components';
import { ShellIcon } from '../icons';
import { withBase } from '../AccountHistoryWorkspace';
import type { AccountGovernancePermissions } from '../workspace-types';
import { SettingsSelect } from './shared';
import type {
  RuntimeDiagnosticData,
  SettingsWorkbenchProps,
  TabbitStatusData,
} from './types';

type ModelProfileItem = {
  id: string;
  name: string;
  provider: string;
  model: string;
  base_url?: string;
  credential_mode?: string;
  credential_required?: boolean;
  credential_configured?: boolean;
  active?: boolean;
  uncertain?: boolean;
};

type ModelProviderCatalogGroup = {
  id?: string;
  provider?: string;
  models?: Array<{ id: string; name?: string }>;
};

type ModelProfileDraft = {
  provider: 'deepseek-official' | 'openai-compatible';
  name: string;
  model: string;
  base_url: string;
  credential_mode: 'api_key' | 'none';
  api_key: string;
};

function isRestrictedCustomModelProvider(): boolean {
  const dataset = globalThis.document?.documentElement?.dataset;
  return dataset?.rwbModelPolicy === 'official-only';
}

type QuickAddPreset = {
  id: 'deepseek-official' | 'openai' | 'minimax' | 'custom';
  label: string;
  iconSrc?: string;
  provider: 'deepseek-official' | 'openai-compatible';
  name: string;
  base_url: string;
  model: string;
};

const QUICK_ADD_PRESETS: readonly QuickAddPreset[] = [
  {
    id: 'deepseek-official',
    label: 'DeepSeek 官方',
    iconSrc: '/static/assets/providers/deepseek.svg',
    provider: 'deepseek-official',
    name: 'DeepSeek 官方',
    base_url: '',
    model: 'deepseek-flash',
  },
  {
    id: 'openai',
    label: 'OpenAI',
    iconSrc: '/static/assets/providers/openai.svg',
    provider: 'openai-compatible',
    name: 'OpenAI API',
    base_url: 'https://api.openai.com/v1',
    model: 'gpt-6.2-sol',
  },
  {
    id: 'minimax',
    label: 'MiniMax',
    iconSrc: '/static/assets/providers/minimax.svg',
    provider: 'openai-compatible',
    name: 'MiniMax CN Coding Plan',
    base_url: 'https://api.minimaxi.com/v1',
    model: 'MiniMax-M3.1-Flash',
  },
  {
    id: 'custom',
    label: '自定义兼容',
    provider: 'openai-compatible',
    name: '',
    base_url: '',
    model: '',
  },
];

function shortEndpointHost(url?: string): string {
  const raw = String(url || '').trim();
  if (!raw) return '';
  try {
    return new URL(raw).host;
  } catch {
    return raw.replace(/^https?:\/\//i, '').replace(/\/.*$/, '');
  }
}

function compatibleModelPresets(draft: { name?: string; base_url?: string }): ReadonlyArray<readonly [string, string]> {
  const hay = `${draft.name || ''} ${draft.base_url || ''}`.toLowerCase();
  if (hay.includes('openai') || hay.includes('api.openai.com')) {
    return [
      ['gpt-6.2-sol', 'gpt-6.2-sol'],
      ['gpt-6.2-astra', 'gpt-6.2-astra'],
      ['gpt-6.1-sol', 'gpt-6.1-sol'],
      ['gpt-5.6-sol', 'gpt-5.6-sol'],
    ];
  }
  if (hay.includes('minimax') || hay.includes('minimaxi.com')) {
    return [
      ['MiniMax-M3.1-Flash', 'MiniMax-M3.1-Flash'],
      ['MiniMax-M3', 'MiniMax-M3'],
      ['MiniMax-M2.7', 'MiniMax-M2.7'],
      ['MiniMax-M2.7-highspeed', 'MiniMax-M2.7-highspeed'],
    ];
  }
  if (hay.includes('阿里') || hay.includes('aliyun') || hay.includes('47.116.25.79')) {
    return [
      ['flash-fast', 'flash-fast'],
      ['deepseek-flash', 'deepseek-flash'],
      ['deepseek-v4-pro', 'deepseek-v4-pro'],
    ];
  }
  return [];
}

function modelProviderIconSrc(item: ModelProfileItem): string | null {
  if (item.provider === 'deepseek-official') return '/static/assets/providers/deepseek.svg';
  const hay = `${item.name || ''} ${item.base_url || ''} ${item.model || ''}`.toLowerCase();
  if (hay.includes('阿里') || hay.includes('aliyun') || hay.includes('dashscope') || hay.includes('bailian')) {
    return '/static/assets/providers/aliyun.svg';
  }
  if (hay.includes('minimax')) return '/static/assets/providers/minimax.svg';
  if (hay.includes('openai') || hay.includes('api.openai.com')) return '/static/assets/providers/openai.svg';
  if (hay.includes('deepseek')) return '/static/assets/providers/deepseek.svg';
  return null;
}

function modelProfileCredentialLabel(item: ModelProfileItem): string {
  if (item.uncertain) return '提交结果未知';
  if (item.credential_required === false || item.credential_mode === 'none') return '无需 Key';
  if (item.credential_configured === true) return '凭据已配置';
  if (item.credential_configured === false) return '未配置凭据';
  return '凭据状态未知';
}

let cachedModelProfiles: ModelProfileItem[] = [];
let cachedModelCatalog: ModelProviderCatalogGroup[] = [];
let modelProfilesPrefetched = false;

export function prefetchModelProfiles() {
  if (modelProfilesPrefetched) return;
  modelProfilesPrefetched = true;
  void Promise.all([
    fetch('/api/research/model-profiles', { credentials: 'same-origin' })
      .then((r) => (r.ok ? r.json() : null))
      .catch(() => null),
    fetch('/api/research/models', { credentials: 'same-origin' })
      .then((r) => (r.ok ? r.json() : null))
      .catch(() => null),
  ]).then(([profilesData, modelsData]) => {
    if (Array.isArray(profilesData?.items)) {
      cachedModelProfiles = profilesData.items as ModelProfileItem[];
    }
    if (Array.isArray(modelsData?.groups)) {
      cachedModelCatalog = modelsData.groups as ModelProviderCatalogGroup[];
    }
  });
}

export function ModelSettingsTab({
  account,
  runtime,
  runtimeLabel,
  runtimeError,
  runtimeErrorCode,
  runtimeErrorStatus,
  runtimeRefreshedAt,
  runtimeRefreshPending,
  runtimeRefreshError,
  runtimeRefreshErrorCode,
  runtimeRefreshErrorStatus,
  onRefreshRuntime,
  onSubpageChange,
  busy,
}: {
  account?: SettingsWorkbenchProps['account'];
  runtime: RuntimeDiagnosticData | null;
  runtimeLabel: string;
  runtimeError?: string;
  runtimeErrorCode?: string;
  runtimeErrorStatus?: number | null;
  runtimeRefreshedAt?: string;
  runtimeRefreshPending?: boolean;
  runtimeRefreshError?: string;
  runtimeRefreshErrorCode?: string;
  runtimeRefreshErrorStatus?: number | null;
  onRefreshRuntime?: () => void;
  onSubpageChange?: (subpage: { label: string; onBack: () => void } | null) => void;
  busy: boolean;
}) {
  const credentialStorageMap: Record<string, string> = {
    system_keychain: '系统 Keychain',
    docker_encrypted: '本实例加密存储',
    docker_encrypted_file: '加密文件存储',
    not_required: '无需凭据',
  };
  const testStatus = runtime?.last_model_test;
  const testText =
    testStatus?.status === 'passed'
      ? '通过（已收到最终文本）'
      : testStatus
        ? `失败：${testStatus.code || 'model_generation_failed'}`
        : '尚未测试';
  const webAccessText =
    typeof runtime?.web_access === 'boolean'
      ? runtime.web_access
        ? '允许'
        : '已禁止'
      : runtime?.web_access && typeof runtime.web_access === 'object'
        ? runtime.web_access.enabled === false
          ? '已禁止'
          : runtime.web_access.mode || '已配置'
        : '未知';
  const researchBotText =
    runtime?.research_bot?.configuration || runtime?.research_bot?.status || '默认';
  const runtimeFailureTitle = runtimeErrorStatus
    ? `Runtime 诊断读取失败（HTTP ${runtimeErrorStatus}）`
    : runtimeErrorCode
      ? `Runtime 诊断读取失败（${runtimeErrorCode}）`
      : 'Runtime 诊断读取失败';
  const runtimeRefreshBlocked =
    runtimeRefreshErrorStatus === 403 || runtimeRefreshErrorCode === 'server_capability_disabled';

  let paperclipEndpoint = '';
  try {
    const rawBridge = globalThis.localStorage?.getItem('rwb.harness.bridge.v1');
    if (rawBridge) {
      const parsed = JSON.parse(rawBridge) as { endpoint?: string };
      const url = String(parsed?.endpoint || '').trim();
      if (/^https?:\/\//i.test(url)) paperclipEndpoint = url;
    }
  } catch {
    paperclipEndpoint = '';
  }

  const [profiles, setProfiles] = useState<ModelProfileItem[]>(() => cachedModelProfiles);
  const [modelCatalog, setModelCatalog] = useState<ModelProviderCatalogGroup[]>(() => cachedModelCatalog);
  const [loadingProfiles, setLoadingProfiles] = useState(() => cachedModelProfiles.length === 0);
  const [profileError, setProfileError] = useState('');
  const [profileNotice, setProfileNotice] = useState('');
  const [profileBusy, setProfileBusy] = useState(false);
  const [openProfileId, setOpenProfileId] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [addPresetId, setAddPresetId] = useState<QuickAddPreset['id']>('openai');
  const [confirmRemoveId, setConfirmRemoveId] = useState<string | null>(null);
  const [confirmClearId, setConfirmClearId] = useState<string | null>(null);

  const globalAccount = (
    globalThis as {
      __RWB_ACCOUNT__?: { permissions?: AccountGovernancePermissions };
    }
  ).__RWB_ACCOUNT__;
  const syncAllowCustomModels =
    account?.permissions?.allow_custom_models ??
    globalAccount?.permissions?.allow_custom_models ??
    true;
  const [allowCustomModels, setAllowCustomModels] = useState<boolean>(syncAllowCustomModels);

  useEffect(() => {
    setAllowCustomModels(syncAllowCustomModels);
  }, [syncAllowCustomModels]);

  useEffect(() => {
    if (!(account || globalAccount) || typeof fetch !== 'function') return;
    let active = true;
    const basePath = (globalThis as { __RWB_BASE_PATH__?: string }).__RWB_BASE_PATH__ || '';
    void fetch(`${basePath}/api/server/me`, {
      credentials: 'same-origin',
      cache: 'no-store',
    })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (!active || !data || typeof data !== 'object') return;
        const nextAllowed = (data as { permissions?: { allow_custom_models?: unknown } }).permissions
          ?.allow_custom_models;
        if (typeof nextAllowed === 'boolean') {
          setAllowCustomModels(nextAllowed);
        }
      })
      .catch(() => {
        /* ignore offline or standalone mode */
      });
    return () => {
      active = false;
    };
  }, [account, globalAccount]);

  const customRestricted = isRestrictedCustomModelProvider();
  const customModelsPolicyBlocked = allowCustomModels === false;
  const ownedRuntime = runtime ? runtime.owned_runtime !== false : true;
  const locked = busy || profileBusy || !ownedRuntime;
  const mutationLocked = locked || customModelsPolicyBlocked;

  const defaultOfficialModels = [
    { id: 'deepseek-flash', name: 'DeepSeek-V41-Flash' },
    { id: 'deepseek-v4-pro', name: 'DeepSeek-V4-Pro' },
  ];
  const officialModels = (() => {
    const groups = modelCatalog.filter((g) => (g.id || g.provider) === 'deepseek-official');
    const items = groups.flatMap((g) => g.models || []);
    return items.length ? items : defaultOfficialModels;
  })();
  const modelDisplayName = (provider: string, modelId: string): string => {
    if (provider === 'deepseek-official') {
      const hit = officialModels.find((m) => m.id === modelId);
      if (hit?.name && hit.name !== hit.id) return `${hit.name} (${hit.id})`;
    }
    return modelId;
  };

  const [draft, setDraft] = useState<ModelProfileDraft>({
    provider: 'deepseek-official',
    name: 'DeepSeek 官方',
    model: 'deepseek-flash',
    base_url: '',
    credential_mode: 'api_key',
    api_key: '',
  });

  const loadProfiles = async () => {
    setLoadingProfiles(true);
    try {
      const [profilesRes, modelsRes] = await Promise.all([
        fetch('/api/research/model-profiles', { credentials: 'same-origin' }),
        fetch('/api/research/models', { credentials: 'same-origin' }).catch(() => null),
      ]);
      const data = await profilesRes.json().catch(() => ({}));
      if (!profilesRes.ok || !Array.isArray(data?.items)) {
        throw new Error(data?.error?.message || data?.detail || data?.message || '模型连接列表不可读取，请刷新状态。');
      }
      const items = data.items as ModelProfileItem[];
      cachedModelProfiles = items;
      setProfiles(items);
      setProfileError('');
      if (modelsRes && modelsRes.ok) {
        const modelsData = await modelsRes.json().catch(() => ({}));
        if (Array.isArray(modelsData?.groups)) {
          cachedModelCatalog = modelsData.groups as ModelProviderCatalogGroup[];
          setModelCatalog(cachedModelCatalog);
        } else if (Array.isArray(modelsData?.items)) {
          cachedModelCatalog = modelsData.items as ModelProviderCatalogGroup[];
          setModelCatalog(cachedModelCatalog);
        } else if (Array.isArray(modelsData?.providers)) {
          cachedModelCatalog = modelsData.providers as ModelProviderCatalogGroup[];
          setModelCatalog(cachedModelCatalog);
        } else if (Array.isArray(modelsData)) {
          cachedModelCatalog = modelsData as ModelProviderCatalogGroup[];
          setModelCatalog(cachedModelCatalog);
        }
      }
    } catch (err) {
      setProfileError(err instanceof Error ? err.message : '读取模型服务商失败');
    } finally {
      setLoadingProfiles(false);
    }
  };

  useEffect(() => {
    void loadProfiles();
  }, []);

  const openEditor = (item: ModelProfileItem) => {
    if (openProfileId === item.id) {
      setOpenProfileId(null);
      setConfirmRemoveId(null);
      setConfirmClearId(null);
      return;
    }
    setAdding(false);
    setConfirmRemoveId(null);
    setConfirmClearId(null);
    setProfileError('');
    setProfileNotice('');
    setDraft({
      provider: item.provider === 'openai-compatible' ? 'openai-compatible' : 'deepseek-official',
      name: item.name || '',
      model: item.model || officialModels[0]?.id || 'deepseek-flash',
      base_url: item.base_url || '',
      credential_mode: item.credential_mode === 'none' ? 'none' : 'api_key',
      api_key: '',
    });
    setOpenProfileId(item.id);
  };

  const applyQuickPreset = (preset: QuickAddPreset) => {
    setAddPresetId(preset.id);
    setDraft({
      provider: preset.provider,
      name: preset.name,
      model:
        preset.provider === 'deepseek-official'
          ? officialModels[0]?.id || preset.model
          : preset.model,
      base_url: preset.base_url,
      credential_mode: 'api_key',
      api_key: '',
    });
  };

  const openAddForm = () => {
    if (adding) {
      setAdding(false);
      return;
    }
    setOpenProfileId(null);
    setConfirmRemoveId(null);
    setConfirmClearId(null);
    setProfileError('');
    setProfileNotice('');
    const initialPreset = customRestricted ? QUICK_ADD_PRESETS[0] : QUICK_ADD_PRESETS[1];
    applyQuickPreset(initialPreset);
    setAdding(true);
  };

  const handleSaveProfile = async (id: string | null, clearKey = false) => {
    if (mutationLocked) return;
    const trimmedName = draft.name.trim();
    const trimmedModel = draft.model.trim();
    if (!trimmedName) {
      setProfileError('请填写连接名称');
      return;
    }
    if (!trimmedModel) {
      setProfileError('请填写模型 ID');
      return;
    }
    const payload: Record<string, unknown> = {
      name: trimmedName,
      provider: draft.provider,
      model: trimmedModel,
    };
    if (draft.provider === 'openai-compatible') {
      const trimmedUrl = draft.base_url.trim();
      if (!trimmedUrl) {
        setProfileError('请填写不含认证信息的服务地址');
        return;
      }
      payload.base_url = trimmedUrl;
      payload.protocol = 'openai-completions';
      payload.credential_mode = draft.credential_mode;
      if (draft.credential_mode !== 'none') {
        if (clearKey) payload.clear_api_key = true;
        else if (draft.api_key.trim()) payload.api_key = draft.api_key.trim();
      }
    } else {
      if (clearKey) payload.clear_api_key = true;
      else if (draft.api_key.trim()) payload.api_key = draft.api_key.trim();
    }

    setProfileBusy(true);
    setProfileError('');
    setProfileNotice('');
    try {
      const url = id
        ? `/api/research/model-profiles/${encodeURIComponent(id)}`
        : '/api/research/model-profiles';
      const res = await fetch(url, {
        method: id ? 'PUT' : 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          'X-Research-User-Action': '?1',
        },
        body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        if (res.status === 403) {
          setAllowCustomModels(false);
          throw new Error(
            data?.error?.message ||
              data?.detail ||
              '当前账号由管理员禁用自定义模型修改，仅可使用默认模型。',
          );
        }
        throw new Error(data?.error?.message || data?.detail || data?.message || '保存模型连接失败');
      }
      setDraft((prev) => ({ ...prev, api_key: '' }));
      setAdding(false);
      setOpenProfileId(null);
      setConfirmClearId(null);
      await loadProfiles();
      onRefreshRuntime?.();
    } catch (err) {
      setProfileError(err instanceof Error ? err.message : '保存模型连接失败');
    } finally {
      setProfileBusy(false);
    }
  };

  const handleActivateProfile = async (id: string) => {
    if (locked) return;
    setProfileBusy(true);
    setProfileError('');
    setProfileNotice('');
    try {
      const res = await fetch(`/api/research/model-profiles/${encodeURIComponent(id)}/activate`, {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          'X-Research-User-Action': '?1',
        },
        body: '{}',
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        if (res.status === 403) {
          throw new Error(
            data?.error?.message ||
              data?.detail ||
              '当前账号由管理员禁用自定义模型修改，仅可使用默认模型。',
          );
        }
        throw new Error(data?.error?.message || data?.detail || data?.message || '切换当前服务商失败');
      }
      await loadProfiles();
      onRefreshRuntime?.();
    } catch (err) {
      setProfileError(err instanceof Error ? err.message : '切换当前服务商失败');
    } finally {
      setProfileBusy(false);
    }
  };

  const handleRemoveProfile = async (id: string) => {
    if (mutationLocked) return;
    setProfileBusy(true);
    setProfileError('');
    setProfileNotice('');
    try {
      const res = await fetch(`/api/research/model-profiles/${encodeURIComponent(id)}`, {
        method: 'DELETE',
        credentials: 'same-origin',
        headers: { 'X-Research-User-Action': '?1' },
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        if (res.status === 403) {
          setAllowCustomModels(false);
          throw new Error(
            data?.error?.message ||
              data?.detail ||
              '当前账号由管理员禁用自定义模型修改，仅可使用默认模型。',
          );
        }
        throw new Error(data?.error?.message || data?.detail || data?.message || '移除连接失败');
      }
      setOpenProfileId(null);
      setConfirmRemoveId(null);
      await loadProfiles();
      onRefreshRuntime?.();
    } catch (err) {
      setProfileError(err instanceof Error ? err.message : '移除连接失败');
    } finally {
      setProfileBusy(false);
    }
  };

  const handleTestGeneration = async () => {
    if (locked) return;
    setProfileBusy(true);
    setProfileError('');
    setProfileNotice('');
    try {
      const res = await fetch('/api/research/runtime/model/test', {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          'X-Research-User-Action': '?1',
        },
        body: '{}',
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || data?.status !== 'passed') {
        throw new Error(data?.error?.message || data?.detail || `真实生成测试失败：${data?.code || 'model_generation_failed'}`);
      }
      setProfileNotice('已收到真实生成的最终文本，当前模型可用。');
      onRefreshRuntime?.();
    } catch (err) {
      setProfileError(err instanceof Error ? err.message : '真实生成测试失败');
    } finally {
      setProfileBusy(false);
    }
  };

  const renderProfileForm = (editingItem: ModelProfileItem | null) => {
    const compatible = draft.provider === 'openai-compatible';
    const keyless = compatible && draft.credential_mode === 'none';
    const officialChoices = officialModels.some((m) => m.id === draft.model)
      ? officialModels
      : [{ id: draft.model, name: draft.model }, ...officialModels];

    const formBody = (
      <div className="rwb-sp-subform rwb-sp-model-form">
        {!editingItem ? (
          <div className="rwb-sp-chip-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">选择服务商</span>
              <span className="rwb-sp-row-desc">选择常用厂商自动填充接口地址与默认模型，或选自定义兼容。</span>
            </div>
            <div className="rwb-sp-channel-quick-bar">
              {QUICK_ADD_PRESETS.filter(
                (p) => !customRestricted || p.provider === 'deepseek-official',
              ).map((preset) => (
                <button
                  key={preset.id}
                  type="button"
                  className={`rwb-sp-channel-quick-btn${addPresetId === preset.id ? ' is-selected' : ''}`}
                  disabled={mutationLocked}
                  onClick={() => applyQuickPreset(preset)}
                >
                  {preset.iconSrc ? (
                    <img src={preset.iconSrc} alt="" className="rwb-sp-channel-quick-icon" />
                  ) : (
                    <ShellIcon name="plug" className="rwb-sp-channel-quick-icon" />
                  )}
                  <span>{preset.label}</span>
                </button>
              ))}
            </div>
          </div>
        ) : null}

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">连接名称</span>
              <span className="rwb-sp-row-desc">用于在列表中区分不同的服务商或账号。</span>
            </div>
            <input
              type="text"
              className="rwb-sp-compact-input is-wide"
              aria-label="连接名称"
              maxLength={80}
              value={draft.name}
              disabled={mutationLocked}
              placeholder="例如 DeepSeek 官方"
              onChange={(e) => setDraft((prev) => ({ ...prev, name: e.target.value }))}
            />
          </div>

          {!compatible ? (
            <div className="rwb-sp-row">
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-title">默认模型</span>
                <span className="rwb-sp-row-desc">DeepSeek 官方接口默认调用的模型。</span>
              </div>
              <SettingsSelect
                id="rwb-model-official-id"
                name="model_official_id"
                label="默认模型"
                value={draft.model}
                disabled={mutationLocked}
                options={officialChoices.map((m) => [
                  m.id,
                  m.name && m.name !== m.id ? `${m.name} (${m.id})` : m.id,
                ] as const)}
                onChange={(next) => setDraft((prev) => ({ ...prev, model: next }))}
              />
            </div>
          ) : (
            <>
              <div className="rwb-sp-row">
                <div className="rwb-sp-row-copy">
                  <span className="rwb-sp-row-title">服务地址</span>
                  <span className="rwb-sp-row-desc">OpenAI Chat Completions 兼容 Base URL。</span>
                </div>
                <input
                  type="url"
                  className="rwb-sp-compact-input is-wide"
                  aria-label="服务地址"
                  value={draft.base_url}
                  disabled={mutationLocked}
                  placeholder="https://api.example.com/v1"
                  onChange={(e) => setDraft((prev) => ({ ...prev, base_url: e.target.value }))}
                />
              </div>

              {(() => {
                const presets = compatibleModelPresets(draft);
                const isCustomModel =
                  presets.length === 0 || !presets.some(([id]) => id === draft.model);
                return (
                  <>
                    {presets.length > 0 ? (
                      <div className="rwb-sp-row">
                        <div className="rwb-sp-row-copy">
                          <span className="rwb-sp-row-title">默认模型</span>
                          <span className="rwb-sp-row-desc">选择该服务商常用模型，或切到自定义填写。</span>
                        </div>
                        <SettingsSelect
                          id="rwb-model-compat-preset"
                          name="model_compat_preset"
                          label="默认模型"
                          value={isCustomModel ? '__custom__' : draft.model}
                          disabled={mutationLocked}
                          options={[...presets, ['__custom__', '自定义模型 ID…'] as const]}
                          onChange={(next) => {
                            if (next === '__custom__') {
                              setDraft((prev) => ({
                                ...prev,
                                model: presets.some(([id]) => id === prev.model) ? '' : prev.model,
                              }));
                            } else {
                              setDraft((prev) => ({ ...prev, model: next }));
                            }
                          }}
                        />
                      </div>
                    ) : null}
                    {isCustomModel ? (
                      <div className="rwb-sp-row">
                        <div className="rwb-sp-row-copy">
                          <span className="rwb-sp-row-title">模型 ID</span>
                          <span className="rwb-sp-row-desc">填写服务商提供的实际模型标识。</span>
                        </div>
                        <input
                          type="text"
                          className="rwb-sp-compact-input is-wide"
                          aria-label="模型 ID"
                          value={draft.model}
                          disabled={mutationLocked}
                          placeholder="例如 gpt-6.2-sol"
                          onChange={(e) => setDraft((prev) => ({ ...prev, model: e.target.value }))}
                        />
                      </div>
                    ) : null}
                  </>
                );
              })()}

              <div className="rwb-sp-row">
                <div className="rwb-sp-row-copy">
                  <span className="rwb-sp-row-title">认证方式</span>
                  <span className="rwb-sp-row-desc">本机回环服务（如 Ollama）可选择无需 Key。</span>
                </div>
                <SettingsSelect
                  id="rwb-model-auth-mode"
                  name="model_auth_mode"
                  label="认证方式"
                  value={draft.credential_mode}
                  disabled={mutationLocked}
                  options={[
                    ['api_key', 'API Key'],
                    ['none', '本机服务，无需 Key'],
                  ]}
                  onChange={(next) =>
                    setDraft((prev) => ({
                      ...prev,
                      credential_mode: next === 'none' ? 'none' : 'api_key',
                    }))
                  }
                />
              </div>
            </>
          )}

          {!keyless ? (
            <div className="rwb-sp-row">
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-title">API Key</span>
                <span className="rwb-sp-row-desc">
                  各连接独立存于系统凭据库，提交即清空、不回填。
                </span>
              </div>
              <input
                type="password"
                className="rwb-sp-secret-input"
                aria-label="API Key"
                autoComplete="new-password"
                spellCheck={false}
                value={draft.api_key}
                disabled={mutationLocked}
                placeholder={editingItem ? '留空保留已有凭据' : '填写 API Key（可稍后配置）'}
                onChange={(e) => setDraft((prev) => ({ ...prev, api_key: e.target.value }))}
              />
            </div>
          ) : null}

          <div className="rwb-sp-form-footer">
            {editingItem ? (
              <div className="rwb-sp-channel-actions rwb-sp-subactions-danger">
                {confirmRemoveId === editingItem.id ? (
                  <button
                    type="button"
                    className="rwb-sp-btn is-danger"
                    disabled={mutationLocked}
                    onClick={() => void handleRemoveProfile(editingItem.id)}
                  >
                    移除
                  </button>
                ) : (
                  <button
                    type="button"
                    className="rwb-sp-btn is-icon is-danger"
                    aria-label="移除"
                    data-tooltip="移除"
                    disabled={mutationLocked}
                    onClick={() => {
                      setConfirmRemoveId(editingItem.id);
                      setConfirmClearId(null);
                    }}
                  >
                    <ShellIcon name="trash" />
                  </button>
                )}
                {!keyless && editingItem.credential_configured ? (
                  confirmClearId === editingItem.id ? (
                    <button
                      type="button"
                      className="rwb-sp-btn is-danger"
                      disabled={mutationLocked}
                      onClick={() => void handleSaveProfile(editingItem.id, true)}
                    >
                      清除
                    </button>
                  ) : (
                    <button
                      type="button"
                      className="rwb-sp-btn is-icon"
                      aria-label="清除凭据"
                      data-tooltip="清除凭据"
                      disabled={mutationLocked}
                      onClick={() => {
                        setConfirmClearId(editingItem.id);
                        setConfirmRemoveId(null);
                      }}
                    >
                      <ShellIcon name="key" />
                    </button>
                  )
                ) : null}
              </div>
            ) : null}
            <div className="rwb-sp-channel-actions">
              {editingItem && !editingItem.active ? (
                <button
                  type="button"
                  className="rwb-sp-btn is-icon"
                  aria-label="设为当前"
                  data-tooltip="设为当前"
                  disabled={locked || Boolean(editingItem.uncertain)}
                  onClick={() => void handleActivateProfile(editingItem.id)}
                >
                  <ShellIcon name="check" />
                </button>
              ) : null}
              {editingItem && editingItem.active ? (
                <button
                  type="button"
                  className="rwb-sp-btn is-icon"
                  aria-label="测试生成"
                  data-tooltip="测试生成"
                  disabled={locked}
                  onClick={() => void handleTestGeneration()}
                >
                  <ShellIcon name="share" />
                </button>
              ) : null}
              <button
                type="button"
                className="rwb-sp-btn is-icon"
                aria-label="取消"
                data-tooltip="取消"
                disabled={profileBusy}
                onClick={() => {
                  setAdding(false);
                  setOpenProfileId(null);
                  setConfirmRemoveId(null);
                  setConfirmClearId(null);
                }}
              >
                <ShellIcon name="close" />
              </button>
              <button
                type="button"
                className="rwb-sp-btn is-icon is-primary"
                aria-label={profileBusy ? '保存中…' : '保存连接'}
                data-tooltip={profileBusy ? '保存中…' : '保存连接'}
                disabled={mutationLocked}
                onClick={() => void handleSaveProfile(editingItem?.id || null, false)}
              >
                <ShellIcon name={profileBusy ? 'spinner' : 'save'} />
              </button>
            </div>
          </div>
        </div>
    );
    return editingItem ? <div className="rwb-sp-subpanel">{formBody}</div> : formBody;
  };

  const closeAddSubpage = () => {
    setAdding(false);
    setProfileError('');
  };

  useEffect(() => {
    if (!onSubpageChange) return;
    if (adding) {
      onSubpageChange({
        label: '新增服务商',
        onBack: () => {
          setAdding(false);
          setProfileError('');
        },
      });
    } else {
      onSubpageChange(null);
    }
    return () => {
      onSubpageChange(null);
    };
  }, [adding, onSubpageChange]);

  const renderAddSubpageForm = () => {
    const compatible = draft.provider === 'openai-compatible';
    const keyless = compatible && draft.credential_mode === 'none';
    const officialChoices = officialModels.some((m) => m.id === draft.model)
      ? officialModels
      : [{ id: draft.model, name: draft.model }, ...officialModels];
    const compatPresets = compatible ? compatibleModelPresets(draft) : [];
    const isCustomModel =
      compatible && (compatPresets.length === 0 || !compatPresets.some(([id]) => id === draft.model));

    return (
      <div className="rwb-sp-subpage" data-model-add-subpage="true">
        <div className="rwb-sp-subpage-head">
          <div className="rwb-sp-row-copy">
            <h2 className="rwb-sp-subpage-title">新增模型服务商</h2>
            <span className="rwb-sp-row-desc">
              选择常用厂商快速填充接口地址与默认模型，凭据独立保存于系统凭据库。
            </span>
          </div>
        </div>

        <div className="rwb-sp-card rwb-sp-subpage-card">
          {profileError ? (
            <div className="rwb-sp-substatus is-danger">
              <span className="rwb-sp-dot is-danger" aria-hidden="true" />
              <span>{profileError}</span>
            </div>
          ) : null}

          <div className="rwb-sp-subpage-body">
            <div className="rwb-sp-field is-full">
              <span className="rwb-sp-field-label">服务商预设</span>
              <div className="rwb-sp-channel-quick-bar">
                {QUICK_ADD_PRESETS.filter(
                  (p) => !customRestricted || p.provider === 'deepseek-official',
                ).map((preset) => (
                  <button
                    key={preset.id}
                    type="button"
                    className={`rwb-sp-channel-quick-btn${addPresetId === preset.id ? ' is-selected' : ''}`}
                    disabled={mutationLocked}
                    onClick={() => applyQuickPreset(preset)}
                  >
                    {preset.iconSrc ? (
                      <img src={preset.iconSrc} alt="" className="rwb-sp-channel-quick-icon" />
                    ) : (
                      <ShellIcon name="plug" className="rwb-sp-channel-quick-icon" />
                    )}
                    <span>{preset.label}</span>
                  </button>
                ))}
              </div>
              {customRestricted ? (
                <span className="rwb-sp-field-hint">
                  当前服务器租户模式仅允许官方模型连接；如需自定义兼容服务商，请使用主管理员账号。
                </span>
              ) : null}
            </div>

            <div className="rwb-sp-subpage-grid">
              <div className="rwb-sp-field">
                <label className="rwb-sp-field-label" htmlFor="rwb-add-model-name">
                  连接名称
                </label>
                <input
                  id="rwb-add-model-name"
                  type="text"
                  className="rwb-sp-subpage-input"
                  aria-label="连接名称"
                  maxLength={80}
                  value={draft.name}
                  disabled={mutationLocked}
                  placeholder="例如 DeepSeek 官方"
                  onChange={(e) => setDraft((prev) => ({ ...prev, name: e.target.value }))}
                />
              </div>

              {!compatible ? (
                <div className="rwb-sp-field">
                  <span className="rwb-sp-field-label">默认模型</span>
                  <SettingsSelect
                    id="rwb-model-official-id"
                    name="model_official_id"
                    label="默认模型"
                    value={draft.model}
                    disabled={mutationLocked}
                    options={officialChoices.map((m) => [
                      m.id,
                      m.name && m.name !== m.id ? `${m.name} (${m.id})` : m.id,
                    ] as const)}
                    onChange={(next) => setDraft((prev) => ({ ...prev, model: next }))}
                  />
                </div>
              ) : (
                <div className="rwb-sp-field">
                  <span className="rwb-sp-field-label">认证方式</span>
                  <SettingsSelect
                    id="rwb-model-auth-mode"
                    name="model_auth_mode"
                    label="认证方式"
                    value={draft.credential_mode}
                    disabled={mutationLocked}
                    options={[
                      ['api_key', 'API Key'],
                      ['none', '本机服务，无需 Key'],
                    ]}
                    onChange={(next) =>
                      setDraft((prev) => ({
                        ...prev,
                        credential_mode: next === 'none' ? 'none' : 'api_key',
                      }))
                    }
                  />
                </div>
              )}

              {compatible ? (
                <>
                  <div className="rwb-sp-field is-full">
                    <label className="rwb-sp-field-label" htmlFor="rwb-add-model-url">
                      服务地址
                    </label>
                    <input
                      id="rwb-add-model-url"
                      type="url"
                      className="rwb-sp-subpage-input"
                      aria-label="服务地址"
                      value={draft.base_url}
                      disabled={mutationLocked}
                      placeholder="https://api.example.com/v1"
                      onChange={(e) => setDraft((prev) => ({ ...prev, base_url: e.target.value }))}
                    />
                    <span className="rwb-sp-field-hint">OpenAI Chat Completions 兼容 Base URL。</span>
                  </div>

                  {compatPresets.length > 0 ? (
                    <div className={`rwb-sp-field${isCustomModel ? '' : ' is-full'}`}>
                      <span className="rwb-sp-field-label">默认模型</span>
                      <SettingsSelect
                        id="rwb-model-compat-preset"
                        name="model_compat_preset"
                        label="默认模型"
                        value={isCustomModel ? '__custom__' : draft.model}
                        disabled={mutationLocked}
                        options={[...compatPresets, ['__custom__', '自定义模型 ID…'] as const]}
                        onChange={(next) => {
                          if (next === '__custom__') {
                            setDraft((prev) => ({
                              ...prev,
                              model: compatPresets.some(([id]) => id === prev.model) ? '' : prev.model,
                            }));
                          } else {
                            setDraft((prev) => ({ ...prev, model: next }));
                          }
                        }}
                      />
                    </div>
                  ) : null}

                  {isCustomModel ? (
                    <div className={`rwb-sp-field${compatPresets.length > 0 ? '' : ' is-full'}`}>
                      <label className="rwb-sp-field-label" htmlFor="rwb-add-model-id">
                        模型 ID
                      </label>
                      <input
                        id="rwb-add-model-id"
                        type="text"
                        className="rwb-sp-subpage-input"
                        aria-label="模型 ID"
                        value={draft.model}
                        disabled={mutationLocked}
                        placeholder="例如 gpt-6.2-sol"
                        onChange={(e) => setDraft((prev) => ({ ...prev, model: e.target.value }))}
                      />
                    </div>
                  ) : null}
                </>
              ) : null}

              {!keyless ? (
                <div className="rwb-sp-field is-full">
                  <label className="rwb-sp-field-label" htmlFor="rwb-add-model-key">
                    API Key
                  </label>
                  <input
                    id="rwb-add-model-key"
                    type="password"
                    className="rwb-sp-subpage-input"
                    aria-label="API Key"
                    autoComplete="new-password"
                    spellCheck={false}
                    value={draft.api_key}
                    disabled={mutationLocked}
                    placeholder="填写 API Key（可稍后配置）"
                    onChange={(e) => setDraft((prev) => ({ ...prev, api_key: e.target.value }))}
                  />
                  <span className="rwb-sp-field-hint">
                    各连接独立存于系统凭据库，提交即清空、不回填。
                  </span>
                </div>
              ) : null}
            </div>
          </div>

          <div className="rwb-sp-form-footer rwb-sp-subpage-footer">
            <button
              type="button"
              className="rwb-sp-btn"
              disabled={profileBusy}
              onClick={closeAddSubpage}
            >
              返回
            </button>
            <button
              type="button"
              className="rwb-sp-btn is-primary"
              disabled={mutationLocked}
              onClick={() => void handleSaveProfile(null, false)}
            >
              {profileBusy ? '保存中…' : '保存连接'}
            </button>
          </div>
        </div>
      </div>
    );
  };

  return (
    <div
      className="rwb-settings-stack"
      data-model-profiles-root="true"
      data-model-profiles-native="true"
    >
      {customModelsPolicyBlocked ? (
        <StatusBanner tone="warning">
          当前账号由管理员禁用自定义模型修改，仅可使用默认模型。
        </StatusBanner>
      ) : null}
      {runtimeError ? (
        <StatusBanner
          tone="danger"
          title="模型运行时诊断异常"
          actions={
            <RefreshButton
              size="sm"
              label="刷新诊断"
              loading={Boolean(busy)}
              disabled={busy}
              data-refresh="true"
              data-runtime-refresh="true"
              onClick={() => onRefreshRuntime?.()}
            />
          }
        >
          {runtimeErrorStatus
            ? `${runtimeError} (HTTP ${runtimeErrorStatus})`
            : runtimeError}
        </StatusBanner>
      ) : null}
      {adding ? (
        renderAddSubpageForm()
      ) : (
      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <h2 className="rwb-sp-group-title">
            模型服务商
            {profiles.length > 0 ? <span className="rwb-sp-group-count">{profiles.length}</span> : null}
          </h2>
          {!adding ? (
            <button
              type="button"
              className="rwb-sp-btn is-primary"
              disabled={mutationLocked}
              onClick={openAddForm}
            >
              <ShellIcon name="plus" />
              <span>添加服务商</span>
            </button>
          ) : null}
        </div>

        {!adding && profileError ? (
          <div className="rwb-sp-card">
            <div className="rwb-sp-substatus is-danger">
              <span className="rwb-sp-dot is-danger" aria-hidden="true" />
              <span>{profileError}</span>
            </div>
          </div>
        ) : null}
        {profileNotice ? (
          <div className="rwb-sp-card">
            <div className="rwb-sp-substatus is-live">
              <span className="rwb-sp-dot is-live" aria-hidden="true" />
              <span>{profileNotice}</span>
            </div>
          </div>
        ) : null}

        {loadingProfiles && profiles.length === 0 ? (
            <div className="rwb-sp-card">
              <div className="rwb-sp-row">
                <div className="rwb-sp-row-copy">
                  <span className="rwb-sp-row-desc">正在读取模型服务商…</span>
                </div>
              </div>
            </div>
          ) : profiles.length === 0 ? (
            <div className="rwb-sp-card">
              <div className="rwb-sp-row">
                <div className="rwb-sp-row-copy">
                  <span className="rwb-sp-row-title">尚未配置模型服务商</span>
                  <span className="rwb-sp-row-desc">
                    仅页面内轻量 AI 辅助（逻辑框架核验、热点研判）需要；深度研究与报告由外部 Harness 执行。
                  </span>
                </div>
                <button
                  type="button"
                  className="rwb-sp-btn is-primary"
                  disabled={mutationLocked}
                  onClick={openAddForm}
                >
                  添加服务商
                </button>
              </div>
            </div>
          ) : (
            <div className="rwb-sp-card rwb-sp-mp-list">
              {[...profiles]
                .sort((a, b) => Number(Boolean(b.active)) - Number(Boolean(a.active)))
                .map((item) => {
                  const isOpen = openProfileId === item.id;
                  const isOfficial = item.provider === 'deepseek-official';
                  const iconSrc = modelProviderIconSrc(item);
                  const endpoint = isOfficial ? 'platform.deepseek.com' : shortEndpointHost(item.base_url);
                  return (
                    <div
                      key={item.id}
                      className={`rwb-sp-mp-item${item.active ? ' is-active' : ''}${isOpen ? ' is-open' : ''}`}
                    >
                      <div className="rwb-sp-mp-head">
                        <button
                          type="button"
                          className="rwb-sp-mp-trigger"
                          aria-label={`编辑 ${item.name}`}
                          aria-expanded={isOpen}
                          onClick={() => openEditor(item)}
                        >
                          <div className="rwb-sp-ds-left">
                            <span
                              className={`rwb-sp-ds-avatar${iconSrc ? ' has-icon is-padded' : ''}`}
                              aria-hidden="true"
                            >
                              {iconSrc ? (
                                <img src={iconSrc} alt="" className="rwb-sp-ds-avatar-img is-contain" />
                              ) : (
                                <ShellIcon
                                  name={item.credential_mode === 'none' ? 'terminal' : 'plug'}
                                  className="rwb-sp-ds-svg-icon"
                                />
                              )}
                            </span>
                            <div className="rwb-sp-row-copy">
                              <div className="rwb-sp-mp-title-line">
                                <span className="rwb-sp-row-title">{item.name}</span>
                                <span className="rwb-sp-mp-model-tag">
                                  {modelDisplayName(item.provider, item.model)}
                                </span>
                              </div>
                              <span className="rwb-sp-row-desc">
                                {[endpoint, modelProfileCredentialLabel(item)]
                                  .filter(Boolean)
                                  .join(' · ')}
                              </span>
                            </div>
                          </div>
                        </button>
                        <div className="rwb-sp-mp-actions">
                          {item.active ? (
                            <span className="rwb-sp-status-pill is-live">
                              <span className="rwb-sp-dot is-live" aria-hidden="true" />
                              <span>使用中</span>
                            </span>
                          ) : (
                            <button
                              type="button"
                              className="rwb-sp-mp-switch-btn"
                              disabled={locked || Boolean(item.uncertain)}
                              onClick={() => void handleActivateProfile(item.id)}
                            >
                              {item.uncertain ? '待确认' : '设为当前'}
                            </button>
                          )}
                          <button
                            type="button"
                            className="rwb-sp-mp-chevron-btn"
                            aria-label={`展开或收起 ${item.name} 配置`}
                            aria-expanded={isOpen}
                            title="展开配置"
                            onClick={() => openEditor(item)}
                          >
                            <ShellIcon
                              name="chevronDown"
                              className={`rwb-sp-collapsible-chevron${isOpen ? ' is-rotated' : ''}`}
                            />
                          </button>
                        </div>
                      </div>
                      {isOpen ? renderProfileForm(item) : null}
                    </div>
                  );
                })}
            </div>
          )}
      </div>
      )}
    </div>
  );
}

export function TabbitCliCard({
  tabbit,
  error,
  errorCode,
  errorStatus,
  busy,
}: {
  tabbit: TabbitStatusData | null;
  error?: string;
  errorCode?: string;
  errorStatus?: number | null;
  busy: boolean;
}) {
  const labels: Record<string, string> = {
    ready: '已就绪',
    disabled: '已关闭',
    launcher_missing: '缺少 CLI',
    browser_offline: '浏览器离线',
    unsupported_version: '版本过低',
    instance_selection_required: '请选择实例',
    error: '诊断失败',
  };
  const status = tabbit?.status || 'error';
  const instances = Array.isArray(tabbit?.instances) ? tabbit.instances : [];
  const saved = tabbit
    ? tabbit.saved_config || {
        browser_enabled: tabbit.browser_enabled !== false,
        web_fetch_enabled: tabbit.web_fetch_enabled === true,
        instance_id: tabbit.selected_instance || tabbit.instance_id || '',
      }
    : {
        browser_enabled: false,
        web_fetch_enabled: false,
        instance_id: '',
      };
  const applied = tabbit ? tabbit.applied_config || saved : saved;

  const [browserEnabled, setBrowserEnabled] = useState(Boolean(saved.browser_enabled));
  const [webFetchEnabled, setWebFetchEnabled] = useState(Boolean(saved.web_fetch_enabled));
  const [instanceId, setInstanceId] = useState(String(tabbit?.selected_instance || tabbit?.instance_id || ''));

  useEffect(() => {
    setBrowserEnabled(Boolean(saved.browser_enabled));
    setWebFetchEnabled(Boolean(saved.web_fetch_enabled));
    setInstanceId(String(tabbit?.selected_instance || tabbit?.instance_id || ''));
  }, [saved.browser_enabled, saved.web_fetch_enabled, tabbit?.selected_instance, tabbit?.instance_id]);

  const isTenantForbidden = Boolean(
    errorStatus === 403 ||
      errorCode === 'server_capability_disabled' ||
      (error && /403|租户|tenant|服务器模式|server_capability_disabled/i.test(error)),
  );

  const subtitle = tabbit
    ? `dsh-tabbit ${tabbit.plugin_version || '0.3.4'} · 浏览器 ${tabbit.browser_version || '未检测到'} · 在线实例 ${tabbit.online_instances ?? 0}`
    : isTenantForbidden
      ? '多用户租户模式已禁用本机浏览器自动化'
      : error
        ? '诊断状态不可用'
        : '正在读取 Tabbit CLI 诊断…';

  return (
    <GlassCard
      title="Tabbit CLI"
      subtitle={subtitle}
      className="settings-card tabbit-settings"
      elevated
      actions={
        <Badge tone={status === 'ready' ? 'success' : 'danger'}>
          {labels[status] || labels.error}
        </Badge>
      }
    >
      {isTenantForbidden ? (
        <StatusBanner tone="warning" className="rwb-settings-banner">
          多用户租户模式下已禁用本机 Tabbit CLI 浏览器配置（403）。
        </StatusBanner>
      ) : !tabbit ? (
        <>
          {error ? (
            <StatusBanner tone="danger" className="rwb-settings-banner">
              {error}
            </StatusBanner>
          ) : (
            <p className="muted" role="status">
              正在读取 Tabbit CLI 诊断状态…
            </p>
          )}
          <div className="button-row">
            <RefreshButton size="sm" label="刷新诊断" loading={Boolean(busy)} disabled={busy} data-tabbit-refresh="" />
          </div>
        </>
      ) : (
        <>
          {error ? (
            <StatusBanner tone="danger" className="rwb-settings-banner">
              {error}
            </StatusBanner>
          ) : null}
          <div className="rwb-tabbit-badges">
            <Badge tone={saved.browser_enabled ? 'success' : 'neutral'}>
              已保存 · 浏览器自动化：{saved.browser_enabled ? '开启' : '关闭'}
            </Badge>
            <Badge tone={saved.web_fetch_enabled ? 'info' : 'neutral'}>
              已保存 · web_fetch：{saved.web_fetch_enabled ? '开启' : '关闭'}
            </Badge>
            <Badge tone={applied.browser_enabled ? 'success' : 'neutral'}>
              Runtime 已应用 · 浏览器：{applied.browser_enabled ? '开启' : '关闭'}
            </Badge>
            <Badge tone={applied.web_fetch_enabled ? 'info' : 'neutral'}>
              Runtime 已应用 · web_fetch：{applied.web_fetch_enabled ? '开启' : '关闭'}
            </Badge>
          </div>

          {tabbit?.restart_required ? (
            <StatusBanner tone="warning" className="rwb-settings-banner">
              配置已保存，需在研究任务空闲后重启 Runtime 才会应用。
            </StatusBanner>
          ) : null}

          <form id="tabbit-settings-form" className="rwb-tabbit-form">
            <ToggleSwitch
              name="browser_enabled"
              label="浏览器自动化"
              description="允许 Agent 按任务使用 tabbit_browser；默认开启。"
              checked={browserEnabled}
              onChange={(event) => {
                const next = event.target.checked;
                setBrowserEnabled(next);
                if (!next) setWebFetchEnabled(false);
              }}
            />
            <ToggleSwitch
              name="web_fetch_enabled"
              label="Tabbit 接管 web_fetch"
              description="使用真实浏览器登录态获取网页；默认关闭，开启时浏览器自动化必须同时开启。"
              checked={webFetchEnabled}
              onChange={(event) => {
                const next = event.target.checked;
                setWebFetchEnabled(next);
                if (next) setBrowserEnabled(true);
              }}
            />
            {instances.length > 1 ? (
              <Field id="tabbit-instance-select" label="运行实例" required>
                {(attrs) => (
                  <Select
                    {...attrs}
                    name="instance_id"
                    required
                    value={instanceId}
                    onChange={(event) => setInstanceId(event.target.value)}
                  >
                    <option value="">请选择实例</option>
                    {instances.map((item) => (
                      <option key={item.id} value={item.id}>
                        {`${item.name || item.id} · ${item.online ? '在线' : '离线'} · ${item.id}`}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
            ) : (
              <input type="hidden" name="instance_id" value={instanceId} />
            )}
            <div className="button-row">
              <Button variant="primary" type="submit" disabled={busy}>
                保存 Tabbit 配置
              </Button>
              <RefreshButton size="sm" label="刷新诊断" loading={Boolean(busy)} disabled={busy} data-tabbit-refresh="" />
            </div>
          </form>

          <p className="small muted">
            Research Workbench 不会下载或升级 Tabbit。缺少 CLI、浏览器离线或版本低于 1.9.0 时，请按{' '}
            <a
              href="https://github.com/Tabbit-Browser/dsh-tabbit#readme"
              target="_blank"
              rel="noopener noreferrer"
            >
              官方安装说明 ↗
            </a>{' '}
            手动处理并重启 Tabbit。
          </p>
          <p className="small muted">
            只读调用依赖调用方的 <code>read_only: true</code> 声明，并非对 Playwright 代码的静态证明；写操作会逐次请求原生审批。
          </p>
        </>
      )}
    </GlassCard>
  );
}

