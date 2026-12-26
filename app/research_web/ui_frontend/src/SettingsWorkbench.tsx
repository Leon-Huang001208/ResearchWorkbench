import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import {
  Badge,
  Button,
  Field,
  GlassCard,
  GlassSurface,
  RefreshButton,
  SecretInput,
  SegmentedControl,
  Select,
  StateView,
  StatusBanner,
  ToggleSwitch,
} from './components';
import { hasShellIcon, ShellIcon } from './icons';
import {
  AccessTerminalsPanel,
  LocalDataBridgeSection,
  resolveBridgeDevices,
  withBase,
  type BridgeStatusData,
} from './AccountHistoryWorkspace';
import { LocalBridgeReportsDirCard, LocalBridgeStatusBar } from './LocalBridgeStatusBar';
import { SystemWorkspace } from './SystemWorkspace';
import { OperationsWorkspace } from './OperationsWorkspace';
import { ProgressWorkspace } from './ProgressWorkspace';
import { UsersManagementTab } from './UsersManagementTab';
import { SecurityAuditTab } from './SecurityAuditTab';
import { PluginsSettingsTab } from './PluginsSettingsTab';
import { ExternalAgentsManager } from './ReportExternalAgentsModal';
import { ExternalHarnessesSettings } from './ExternalHarnessesSettings';
import { DataHubCenterWorkspace } from './datahub-center/DataHubCenterWorkspace';
import { readAccountPreferences, saveAccountPreferences } from './device-prefs';
import type {
  AccountGovernancePermissions,
  OperationsWorkspaceProps,
  ProgressWorkspaceProps,
} from './workspace-types';
import './styles/settings-panel.css';

export type SettingsSectionId =
  | 'general'
  | 'appearance'
  | 'chart'
  | 'account'
  | 'users'
  | 'security'
  | 'model'
  | 'agents'
  | 'data'
  | 'knowledge'
  | 'local'
  | 'channels'
  | 'hot'
  | 'docs'
  | 'system'
  | 'operations'
  | 'plugins'
  | 'progress'
  | 'legacy';

export interface SettingsSectionMeta {
  id: SettingsSectionId;
  label: string;
  group?: string;
  icon?: string;
  eyebrow: string;
  description: string;
  accountOnly?: boolean;
  adminOnly?: boolean;
  refreshable?: boolean;
}

export interface AppearanceChoice {
  name: 'glass' | 'motion' | 'density';
  label: string;
  choices: ReadonlyArray<readonly [string, string]>;
}

export interface DiscoveryTrackingUser {
  id: string;
  username: string;
  role?: string;
}

export interface DiscoveryTrackingDiagnostic {
  status: string;
  mode: 'loading' | 'standalone' | 'multiuser' | 'restricted' | 'error';
  httpStatus?: number | null;
  detail?: string;
  paused?: boolean;
  checkedAt?: string;
  controlPending?: boolean;
  controlError?: string;
  controlMessage?: string;
  users?: DiscoveryTrackingUser[];
}

export interface AppearanceSyncState {
  status: 'local' | 'saving' | 'synced';
  message?: string;
}

export interface DeliveryChannelActionResult {
  ok: boolean;
  error?: string;
  status?: number | null;
  code?: string;
  data?: {
    ok?: boolean;
    channel_id?: string;
    kind?: string;
    status?: string;
    delivered_at?: string;
    latency_ms?: number;
  };
}

export interface DeliveryChannelItem {
  id: string;
  name: string;
  kind: 'webhook' | 'smtp' | 'feishu' | 'feishu_app' | 'wecom' | 'dingtalk';
  enabled: boolean;
  configured?: boolean;
}

export interface DeliveryChannelSavePayload {
  id?: string;
  name: string;
  kind: 'webhook' | 'smtp' | 'feishu' | 'feishu_app' | 'wecom' | 'dingtalk';
  enabled: boolean;
  endpoint?: string;
  app_id?: string;
  receive_id?: string;
  receive_id_type?: 'open_id' | 'user_id' | 'chat_id';
  smtp_host?: string;
  smtp_port?: number;
  smtp_username?: string | null;
  sender?: string;
  recipients?: string[];
  secret?: string;
}

export interface ChartChipSettings {
  algorithm: 'triangle' | 'uniform';
  decay: number;
  peakUpperPct: number;
  peakLowerPct: number;
  showPeak: boolean;
  ageShort: number;
  ageMiddle: number;
  ageLong: number;
  visibleAges: string[];
  overlayEnabled: boolean;
  overlayDays: number;
}

export interface ChartPreferencesData {
  panels: string[];
  favorites: string[];
  indicator_settings: Record<string, Record<string, number>>;
  chip_settings: ChartChipSettings;
  revision?: number;
}

export interface TabbitInstanceInfo {
  id: string;
  name?: string;
  online?: boolean;
}

export interface TabbitStatusData {
  status?: string;
  plugin_version?: string;
  browser_version?: string;
  online_instances?: number;
  selected_instance?: string | null;
  instance_id?: string | null;
  browser_enabled?: boolean;
  web_fetch_enabled?: boolean;
  restart_required?: boolean;
  saved_config?: { browser_enabled?: boolean; web_fetch_enabled?: boolean; instance_id?: string | null };
  applied_config?: { browser_enabled?: boolean; web_fetch_enabled?: boolean; instance_id?: string | null };
  instances?: TabbitInstanceInfo[];
}

export interface RuntimeDiagnosticData {
  connected?: boolean;
  version?: string;
  execution_engine?: string;
  execution_mode?: string;
  owned_runtime?: boolean;
  provider?: string;
  model?: string;
  credential_configured?: boolean;
  credential_storage?: string;
  configuration_saved?: boolean;
  configuration_uncertain?: boolean;
  runtime_applied?: boolean;
  last_model_test?: { status?: string; code?: string } | null;
  web_access?: boolean | { enabled?: boolean; mode?: string } | null;
  research_bot?: { configuration?: string; status?: string } | null;
  message?: string;
}

export interface SettingsWorkbenchProps {
  section: SettingsSectionId;
  sections: SettingsSectionMeta[];
  account: {
    id?: string;
    username?: string;
    role?: string;
    primary?: boolean;
    mcp_readonly_enabled?: boolean;
    email?: string | null;
    storage_used_bytes?: number;
    storage_quota_bytes?: number;
    quota_status?: 'normal' | 'warning' | 'exceeded' | string;
    permissions?: AccountGovernancePermissions;
  } | null;
  busy: boolean;
  appearanceFields: AppearanceChoice[];
  appearanceSync?: AppearanceSyncState;
  onUpdateAppearance?: (payload: Record<string, unknown>) => Promise<{ ok: boolean; error?: string }> | void;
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
  tabbit: TabbitStatusData | null;
  tabbitError?: string;
  tabbitErrorCode?: string;
  tabbitErrorStatus?: number | null;
  localCategory: string;
  localIntegrations?: {
    platform?: string;
    service?: { status?: string; label?: string; url?: string };
    summary?: { available?: number; needs_attention?: number; total?: number };
    items?: Array<{
      id: string;
      name?: string;
      label?: string;
      category?: string;
      status?: string;
      summary?: string;
      detail?: string;
      bucket?: string;
      implemented?: boolean;
      applicable?: boolean;
      details?: Record<string, unknown>;
    }>;
    integration_status?: {
      items?: Array<{
        id: string;
        bucket?: string;
        status?: string;
        details?: Record<string, unknown>;
      }>;
    } | null;
  } | null;
  localVerificationTarget?: string;
  onToggleOfficeAutoConsent?: (currentlyEnabled: boolean) => void;
  connections?: {
    sources?: Array<Record<string, unknown>>;
    groups?: Array<{ id?: string; label?: string; name?: string; source_ids?: string[] }>;
    migration?: { available?: boolean; targets?: Array<string | { source_id?: string; label?: string }> };
  } | null;
  selectedConnectionId?: string;
  connectionDetailOpen?: boolean;
  selectedConnectionConfiguration?: Record<string, unknown> | null;
  onToggleConnectionConsent?: (sourceId: string, currentlyEnabled: boolean) => void;
  onSaveConnectionSilent?: (sourceId: string, payload: Record<string, unknown>) => Promise<void> | void;
  onRemoveConnection?: (sourceId: string) => void;
  connectionsHtml?: string;
  localIntegrationsHtml?: string;
  hotHtml?: string;
  hotState?: {
    status?: { state?: string; model?: string } | null;
    config?: Record<string, unknown> | null;
    loading?: boolean;
    busy?: boolean;
    error?: string;
    message?: string;
    pending?: { body?: { requestId?: string; runId?: string } } | null;
  } | null;
  discoveryTracking: DiscoveryTrackingDiagnostic;
  onRefreshDiscoveryTracking?: () => void;
  onControlDiscoveryTracking?: (payload: {
    action: 'refresh_status' | 'pause' | 'resume';
    targetUserId?: string;
  }) => Promise<void> | void;
  deliveryChannels: {
    items: DeliveryChannelItem[];
    loading: boolean;
    saving: boolean;
    error: string;
    errorStatus?: number | null;
    errorCode?: string;
  };
  onSaveDeliveryChannel?: (payload: DeliveryChannelSavePayload) => Promise<{ ok: boolean; error?: string }>;
  onDeleteDeliveryChannel?: (channelId: string) => Promise<DeliveryChannelActionResult>;
  onTestDeliveryChannel?: (channelId: string) => Promise<DeliveryChannelActionResult>;
  chartPreferences: {
    data: ChartPreferencesData | null;
    loading: boolean;
    saving: boolean;
    error: string;
  };
  onSaveChartPreferences?: (payload: ChartPreferencesData) => Promise<{ ok: boolean; error?: string }>;
  operationsProps?: OperationsWorkspaceProps | null;
  progressProps?: ProgressWorkspaceProps | null;
  onMountPluginHost?: (el: HTMLElement | null) => void;
}

const THEME_OPTIONS: ReadonlyArray<readonly [string, string]> = [
  ['system', '跟随系统'],
  ['light', '浅色'],
  ['dark', '深色'],
];

const FONT_SCALE_OPTIONS = [
  { value: 'compact', label: '紧凑' },
  { value: 'default', label: '标准' },
  { value: 'large', label: '大号' },
] as const;

const RAIL_MODE_OPTIONS = [
  { value: 'standard', label: '标准导航栏' },
  { value: 'compact', label: '紧凑导航栏' },
] as const;

const CHANNEL_KIND_OPTIONS: ReadonlyArray<readonly [DeliveryChannelItem['kind'], string]> = [
  ['webhook', '签名 Webhook'],
  ['smtp', 'SMTP 邮件'],
  ['feishu', '飞书机器人'],
  ['feishu_app', '飞书自建应用（单聊）'],
  ['wecom', '企业微信机器人'],
  ['dingtalk', '钉钉机器人'],
];

const FEISHU_RECEIVE_ID_TYPE_OPTIONS: ReadonlyArray<
  readonly [NonNullable<DeliveryChannelSavePayload['receive_id_type']>, string]
> = [
  ['open_id', '个人 open_id'],
  ['user_id', '用户 user_id'],
  ['chat_id', '群聊 chat_id'],
];

const INDICATOR_DEFS: ReadonlyArray<{
  id: string;
  name: string;
  fields: ReadonlyArray<{ key: string; label: string; min: number; max: number; step: number; integer: boolean; def: number }>;
}> = [
  { id: 'volume', name: '成交量', fields: [{ key: 'short', label: '短期', min: 1, max: 250, step: 1, integer: true, def: 5 }, { key: 'long', label: '长期', min: 1, max: 250, step: 1, integer: true, def: 10 }] },
  { id: 'macd', name: 'MACD', fields: [{ key: 'fast', label: '快线', min: 1, max: 250, step: 1, integer: true, def: 12 }, { key: 'slow', label: '慢线', min: 2, max: 250, step: 1, integer: true, def: 26 }, { key: 'signal', label: '信号线', min: 1, max: 250, step: 1, integer: true, def: 9 }] },
  { id: 'kdj', name: 'KDJ', fields: [{ key: 'period', label: '周期', min: 1, max: 250, step: 1, integer: true, def: 9 }, { key: 'k', label: 'K', min: 1, max: 250, step: 1, integer: true, def: 3 }, { key: 'd', label: 'D', min: 1, max: 250, step: 1, integer: true, def: 3 }] },
  { id: 'rsi', name: 'RSI', fields: [{ key: 'short', label: '短', min: 1, max: 248, step: 1, integer: true, def: 6 }, { key: 'middle', label: '中', min: 2, max: 249, step: 1, integer: true, def: 12 }, { key: 'long', label: '长', min: 3, max: 250, step: 1, integer: true, def: 24 }] },
  { id: 'boll', name: 'BOLL', fields: [{ key: 'period', label: '周期', min: 2, max: 250, step: 1, integer: true, def: 20 }, { key: 'deviation', label: '倍数', min: 0.1, max: 10, step: 0.1, integer: false, def: 2 }] },
  { id: 'wr', name: 'W&R', fields: [{ key: 'long', label: '长期', min: 2, max: 250, step: 1, integer: true, def: 10 }, { key: 'short', label: '短期', min: 1, max: 249, step: 1, integer: true, def: 6 }] },
  { id: 'sar', name: 'SAR', fields: [{ key: 'step', label: '步长', min: 0.001, max: 1, step: 0.001, integer: false, def: 0.02 }, { key: 'maximum', label: '极值', min: 0.001, max: 1, step: 0.001, integer: false, def: 0.2 }] },
  { id: 'dmi', name: 'DMI', fields: [{ key: 'period', label: '周期', min: 2, max: 250, step: 1, integer: true, def: 14 }, { key: 'adx', label: 'ADX', min: 1, max: 250, step: 1, integer: true, def: 6 }] },
  { id: 'cci', name: 'CCI', fields: [{ key: 'period', label: '周期', min: 2, max: 250, step: 1, integer: true, def: 14 }] },
  { id: 'bias', name: 'BIAS', fields: [{ key: 'short', label: '短', min: 1, max: 248, step: 1, integer: true, def: 6 }, { key: 'middle', label: '中', min: 2, max: 249, step: 1, integer: true, def: 12 }, { key: 'long', label: '长', min: 3, max: 250, step: 1, integer: true, def: 24 }] },
  { id: 'roc', name: 'ROC', fields: [{ key: 'period', label: '周期', min: 1, max: 250, step: 1, integer: true, def: 12 }, { key: 'average', label: '均线', min: 1, max: 250, step: 1, integer: true, def: 6 }] },
  { id: 'obv', name: 'OBV', fields: [{ key: 'average', label: '均线', min: 1, max: 250, step: 1, integer: true, def: 30 }] },
  { id: 'vr', name: 'VR', fields: [{ key: 'period', label: '周期', min: 1, max: 250, step: 1, integer: true, def: 26 }, { key: 'average', label: '均线', min: 1, max: 250, step: 1, integer: true, def: 6 }] },
  { id: 'emv', name: 'EMV', fields: [{ key: 'period', label: '周期', min: 1, max: 250, step: 1, integer: true, def: 14 }, { key: 'average', label: '均线', min: 1, max: 250, step: 1, integer: true, def: 9 }] },
  { id: 'atr', name: 'ATR', fields: [{ key: 'period', label: '周期', min: 1, max: 250, step: 1, integer: true, def: 14 }] },
];

const DEFAULT_PANELS = ['volume'];
const DEFAULT_FAVORITES = ['volume', 'macd', 'kdj', 'rsi', 'boll', 'wr', 'sar'];

const DEFAULT_CHIP_SETTINGS: ChartChipSettings = {
  algorithm: 'triangle',
  decay: 1,
  peakUpperPct: 10,
  peakLowerPct: 10,
  showPeak: true,
  ageShort: 2,
  ageMiddle: 10,
  ageLong: 100,
  visibleAges: ['long', 'middle', 'short', 'ultra'],
  overlayEnabled: false,
  overlayDays: 100,
};

const CHIP_AGE_LABELS: ReadonlyArray<readonly [string, string]> = [
  ['long', '长线筹码'],
  ['middle', '中线筹码'],
  ['short', '短线筹码'],
  ['ultra', '超短筹码'],
];

function defaultIndicatorSettingsMap(): Record<string, Record<string, number>> {
  const result: Record<string, Record<string, number>> = {};
  for (const def of INDICATOR_DEFS) {
    const entry: Record<string, number> = {};
    for (const field of def.fields) entry[field.key] = field.def;
    result[def.id] = entry;
  }
  return result;
}

function normalizeChartPreferencesDraft(input: ChartPreferencesData | null): ChartPreferencesData {
  const defaults = defaultIndicatorSettingsMap();
  const rawIndicators = input?.indicator_settings || {};
  const indicator_settings: Record<string, Record<string, number>> = {};
  for (const def of INDICATOR_DEFS) {
    indicator_settings[def.id] = { ...defaults[def.id], ...(rawIndicators[def.id] || {}) };
  }
  const chip = input?.chip_settings || DEFAULT_CHIP_SETTINGS;
  return {
    panels: Array.isArray(input?.panels) ? [...input.panels] : [...DEFAULT_PANELS],
    favorites: Array.isArray(input?.favorites) ? [...input.favorites] : [...DEFAULT_FAVORITES],
    indicator_settings,
    chip_settings: {
      ...DEFAULT_CHIP_SETTINGS,
      ...chip,
      visibleAges: Array.isArray(chip.visibleAges) ? [...chip.visibleAges] : [...DEFAULT_CHIP_SETTINGS.visibleAges],
    },
  };
}

interface AppearanceApiShape {
  controller?: { preference?: string; resolved?: string; setPreference?: (v: string) => string };
  appearance?: {
    get?: (k: string) => string;
    set?: (k: string, v: string) => string;
    reset?: () => Record<string, string>;
    snapshot?: () => Record<string, string>;
  };
  resetDefaults?: () => void;
}

function readAppearanceState() {
  const api = (globalThis as { __RWB_APPEARANCE__?: AppearanceApiShape }).__RWB_APPEARANCE__;
  const ds = typeof document !== 'undefined' ? document.documentElement?.dataset : undefined;
  const snap = api?.appearance?.snapshot?.() || {};
  return {
    themePreference: api?.controller?.preference || ds?.themePreference || 'system',
    glass: snap.glass || ds?.glass || 'frosted',
    motion: snap.motion || ds?.motion || 'system',
    density: snap.density || ds?.density || 'comfortable',
    contrast: snap.contrast || ds?.contrast || 'standard',
    fontScale: snap.fontScale || ds?.fontScale || 'default',
    railMode: snap.railMode || ds?.railMode || 'standard',
  };
}

const THEME_PRESET_OPTIONS = [
  {
    id: 'zinc',
    label: '默认中性',
    lightStops: ['#ffffff', '#eceef5', '#d5d9e8'],
    darkStops: ['#2f3340', '#484d60', '#14161c'],
  },
  {
    id: 'rose',
    label: '玫瑰粉',
    lightStops: ['#f44d98', '#f59fc6', '#fdf2f7'],
    darkStops: ['#4f1632', '#9e1957', '#1a0b14'],
  },
  {
    id: 'grove',
    label: '林间绿',
    lightStops: ['#2f9468', '#a8d5be', '#f2efe2'],
    darkStops: ['#4f5738', '#2f8a5b', '#13281d'],
  },
  {
    id: 'ocean',
    label: '深海蓝',
    lightStops: ['#2b82c9', '#8cc2e0', '#e5f0f4'],
    darkStops: ['#264c5a', '#2e7ba8', '#112230'],
  },
  {
    id: 'ember',
    label: '暖琥珀',
    lightStops: ['#c96f3a', '#e8b38f', '#f6efe4'],
    darkStops: ['#5c3c24', '#a8642d', '#24150c'],
  },
  {
    id: 'iris',
    label: '鸢尾紫',
    lightStops: ['#7c5cd6', '#c1b0ec', '#f3ebf8'],
    darkStops: ['#4d386b', '#6849bd', '#1a132b'],
  },
] as const;

function ThemeOrbSvg({
  id,
  mode,
  stops,
  ring,
}: {
  id: string;
  mode: 'light' | 'dark';
  stops: readonly [string, string, string];
  ring: boolean;
}) {
  const gradId = `rwb-orb-${id}-${mode}`;
  return (
    <svg className="rwb-sp-orb-svg" viewBox="0 0 56 56" aria-hidden="true">
      <defs>
        <linearGradient id={gradId} x1="82%" y1="14%" x2="18%" y2="86%">
          <stop offset="0%" stopColor={stops[0]} />
          <stop offset="52%" stopColor={stops[1]} />
          <stop offset="100%" stopColor={stops[2]} />
        </linearGradient>
      </defs>
      {ring ? (
        <circle cx="28" cy="28" r="26.5" fill="none" stroke="var(--accent)" strokeWidth="2" />
      ) : null}
      <circle cx="28" cy="28" r="22" fill={`url(#${gradId})`} stroke="currentColor" strokeOpacity="0.14" strokeWidth="1" />
    </svg>
  );
}

const UI_FONT_OPTIONS = [
  ['system', '系统默认'],
  ['hiragino', '冬青黑体'],
  ['serif', '衬线研报（宋体）'],
] as const;

const MONO_FONT_OPTIONS = [
  ['sans', '系统无衬线（推荐）'],
  ['din', '金融窄体（DIN）'],
  ['sf-mono', 'SF Mono'],
  ['menlo', 'Menlo'],
] as const;

const UI_FONT_MAP: Record<string, string> = {
  system: "-apple-system, BlinkMacSystemFont, 'SF Pro Text', 'Segoe UI', 'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', sans-serif",
  serif: "Georgia, 'Songti SC', 'STSong', 'Noto Serif CJK SC', serif",
  hiragino: "'Hiragino Sans GB', 'Helvetica Neue', 'PingFang SC', sans-serif",
  heiti: "'Helvetica Neue', 'Heiti SC', 'STHeiti', sans-serif",
};

const MONO_FONT_MAP: Record<string, string> = {
  sans: "-apple-system, BlinkMacSystemFont, 'SF Pro Text', 'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', sans-serif",
  din: "'DIN Alternate', 'Helvetica Neue', -apple-system, BlinkMacSystemFont, 'PingFang SC', 'Microsoft YaHei', sans-serif",
  'sf-mono': "'SF Mono', ui-monospace, SFMono-Regular, Menlo, Consolas, monospace",
  menlo: "Menlo, ui-monospace, monospace",
  monaco: "Monaco, ui-monospace, monospace",
  courier: "'Courier New', Courier, monospace",
};

const MARKET_COLOR_OPTIONS = [
  ['cn', '红涨绿跌（A股）'],
  ['intl', '绿涨红跌（国际）'],
] as const;

function readExtraAppearance() {
  try {
    const legacyPreset = localStorage.getItem('rwb_theme_preset') || 'zinc';
    const lightPreset = localStorage.getItem('rwb_theme_preset_light') || legacyPreset;
    const darkPreset = localStorage.getItem('rwb_theme_preset_dark') || legacyPreset;
    const rawContrastV3 = localStorage.getItem('rwb_contrast_v3');
    let contrastPct = 0;
    if (rawContrastV3 !== null && rawContrastV3 !== '' && Number.isFinite(Number(rawContrastV3))) {
      contrastPct = Math.min(100, Math.max(0, Math.round(Number(rawContrastV3))));
    }
    const rawTransStr = localStorage.getItem('rwb_glass_transparency_v2');
    let glassTransparency = 100;
    if (rawTransStr !== null && rawTransStr !== '' && Number.isFinite(Number(rawTransStr))) {
      glassTransparency = Math.min(100, Math.max(0, Math.round(Number(rawTransStr))));
    }
    const rawUiFont = localStorage.getItem('rwb_ui_font') || 'system';
    const rawNumFont = localStorage.getItem('rwb_num_font') || localStorage.getItem('rwb_mono_font') || 'sans';
    const marketColor = localStorage.getItem('rwb_market_color') === 'intl' ? 'intl' : 'cn';
    const tabularNums = localStorage.getItem('rwb_tabular_nums') !== 'off';
    return {
      lightPreset,
      darkPreset,
      contrastPct: Math.min(100, Math.max(0, contrastPct)),
      glassTransparency,
      uiFont: UI_FONT_MAP[rawUiFont] ? rawUiFont : 'system',
      monoFont: MONO_FONT_MAP[rawNumFont] ? rawNumFont : 'sans',
      marketColor,
      tabularNums,
    };
  } catch {
    return {
      lightPreset: 'zinc',
      darkPreset: 'zinc',
      contrastPct: 0,
      glassTransparency: 100,
      uiFont: 'system',
      monoFont: 'sans',
      marketColor: 'cn' as const,
      tabularNums: true,
    };
  }
}

function applyExtraAppearance(next: {
  lightPreset: string;
  darkPreset: string;
  contrastPct: number;
  glassTransparency: number;
  uiFont: string;
  monoFont: string;
  marketColor: string;
  tabularNums: boolean;
}) {
  const root = document.documentElement;
  const resolvedMode = root.dataset.theme === 'dark' ? 'dark' : 'light';
  const activePreset = resolvedMode === 'dark' ? next.darkPreset : next.lightPreset;
  if (activePreset && activePreset !== 'zinc') root.dataset.themePreset = activePreset;
  else delete root.dataset.themePreset;
  delete root.dataset.accent;
  root.dataset.marketColor = next.marketColor === 'intl' ? 'intl' : 'cn';
  root.dataset.tabularNums = next.tabularNums ? 'on' : 'off';
  const contrastPct = Math.min(100, Math.max(0, Math.round(next.contrastPct)));
  const contrastT = contrastPct / 100;
  root.style.setProperty('--rwb-contrast-pct', `${contrastPct}%`);
  root.style.setProperty('--rwb-line-mix', `${Math.round(12 + contrastT * 18)}%`);
  root.style.setProperty('--rwb-control-line-mix', `${Math.round(20 + contrastT * 24)}%`);
  root.style.setProperty('--rwb-muted-mix', `${Math.round(56 + contrastT * 26)}%`);
  if (contrastPct > 0) root.dataset.contrastCustom = 'on';
  else delete root.dataset.contrastCustom;
  if (contrastPct >= 80) root.dataset.contrastLevel = 'high';
  else if (contrastPct >= 45) root.dataset.contrastLevel = 'medium';
  else delete root.dataset.contrastLevel;
  const transparency = Math.min(100, Math.max(0, Math.round(next.glassTransparency)));
  const t = transparency / 100;
  const glassOpacity = Math.round(100 - t * 88);
  root.style.setProperty('--rwb-glass-opacity', `${glassOpacity}%`);
  root.style.setProperty('--rwb-glass-panel-opacity', `${Math.round(100 - t * 56)}%`);
  root.style.setProperty('--rwb-glass-rail-opacity', `${Math.round(100 - t * 58)}%`);
  root.style.setProperty('--rwb-glass-card-opacity', `${Math.round(100 - t * 64)}%`);
  root.style.setProperty('--rwb-glass-blur', `${Math.round(t * 16)}px`);
  root.style.setProperty('--rwb-glass-sat', `${Math.round(100 + t * 120)}%`);
  root.style.setProperty('--rwb-glass-bright', (1 + t * 0.06).toFixed(3));
  root.dataset.glass = transparency <= 0 ? 'solid' : transparency >= 45 ? 'liquid' : 'frosted';
  const resolvedUiFont = UI_FONT_MAP[next.uiFont] || UI_FONT_MAP.system;
  root.style.fontFamily = resolvedUiFont;
  if (document.body) document.body.style.fontFamily = resolvedUiFont;
  const resolvedNumFont = MONO_FONT_MAP[next.monoFont] || MONO_FONT_MAP.sans;
  root.style.setProperty('--font-num', resolvedNumFont);
  try {
    localStorage.setItem('rwb_theme_preset_light', next.lightPreset);
    localStorage.setItem('rwb_theme_preset_dark', next.darkPreset);
    localStorage.removeItem('rwb_accent_color');
    localStorage.setItem('rwb_contrast_v3', String(contrastPct));
    localStorage.setItem('rwb_glass_transparency_v2', String(transparency));
    localStorage.setItem('rwb_glass_opacity', String(glassOpacity));
    localStorage.setItem('rwb_ui_font', next.uiFont);
    localStorage.setItem('rwb_num_font', next.monoFont);
    localStorage.setItem('rwb_market_color', next.marketColor === 'intl' ? 'intl' : 'cn');
    localStorage.setItem('rwb_tabular_nums', next.tabularNums ? 'on' : 'off');
  } catch {
    // ignore storage errors
  }
}

function SettingsSelect({
  id,
  name,
  label,
  value,
  options,
  disabled,
  onChange,
}: {
  id: string;
  name: string;
  label: string;
  value: string;
  options: ReadonlyArray<readonly [string, string]>;
  disabled?: boolean;
  onChange: (value: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const prevValueRef = useRef(value);
  const [rollSeq, setRollSeq] = useState(0);
  const activeIndex = Math.max(0, options.findIndex(([optVal]) => optVal === value));
  const activeOption = options[activeIndex] || options[0];
  const [hoveredIndex, setHoveredIndex] = useState<number | null>(null);
  const gliderIndex = hoveredIndex !== null ? hoveredIndex : activeIndex;

  useEffect(() => {
    if (prevValueRef.current !== value) {
      prevValueRef.current = value;
      setRollSeq((seq) => seq + 1);
    }
  }, [value]);

  useEffect(() => {
    if (disabled) setOpen(false);
  }, [disabled]);

  useEffect(() => {
    if (!open) {
      setHoveredIndex(null);
      return;
    }
    const onPointerDown = (event: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation();
        setOpen(false);
      } else if (event.key === 'ArrowDown') {
        event.preventDefault();
        setHoveredIndex((prev) => ((prev !== null ? prev : activeIndex) + 1) % options.length);
      } else if (event.key === 'ArrowUp') {
        event.preventDefault();
        setHoveredIndex((prev) => ((prev !== null ? prev : activeIndex) - 1 + options.length) % options.length);
      } else if (event.key === 'Enter' && hoveredIndex !== null && options[hoveredIndex]) {
        event.preventDefault();
        onChange(options[hoveredIndex][0]);
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown, true);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown, true);
    };
  }, [open, activeIndex, hoveredIndex, options, onChange]);

  return (
    <div ref={rootRef} className={`rwb-sp-dropdown${open ? ' is-open' : ''}`}>
      <select
        id={id}
        className="rwb-sr-only"
        tabIndex={-1}
        aria-hidden="true"
        data-appearance-option={name}
        value={value}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value)}
      >
        {options.map(([optVal, optLabel]) => (
          <option key={optVal} value={optVal}>
            {optLabel}
          </option>
        ))}
      </select>
      <button
        type="button"
        className="rwb-sp-dropdown-trigger"
        aria-label={label}
        aria-haspopup="listbox"
        aria-expanded={open}
        disabled={disabled}
        onClick={() => {
          if (!disabled) setOpen((prev) => !prev);
        }}
      >
        <span
          key={rollSeq}
          className={rollSeq > 0 ? 'rwb-sp-dropdown-value is-rolling' : 'rwb-sp-dropdown-value'}
        >
          {activeOption?.[1] || value}
        </span>
        <ShellIcon name="chevron" className="rwb-sp-dropdown-chevron" />
      </button>
      <div
        className="rwb-sp-dropdown-menu"
        role="listbox"
        aria-label={label}
        aria-hidden={!open}
        onMouseLeave={() => setHoveredIndex(null)}
      >
        <span
          className="rwb-sp-dropdown-glider"
          aria-hidden="true"
          style={{
            transform: `translateY(calc(${gliderIndex} * (1.75rem + 2px)))`,
          }}
        />
        {options.map(([optVal, optLabel], idx) => {
          const selected = optVal === value;
          return (
            <button
              key={optVal}
              type="button"
              role="option"
              tabIndex={open ? 0 : -1}
              aria-selected={selected}
              className={`rwb-sp-dropdown-option${selected ? ' is-selected' : ''}`}
              onMouseEnter={() => setHoveredIndex(idx)}
              onFocus={() => setHoveredIndex(idx)}
              onClick={() => {
                onChange(optVal);
                setOpen(false);
              }}
            >
              {optLabel}
            </button>
          );
        })}
      </div>
    </div>
  );
}

function FieldResetButton({
  visible,
  label,
  onClick,
}: {
  visible: boolean;
  label: string;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      className={`rwb-sp-inline-reset${visible ? ' is-visible' : ''}`}
      aria-label={`恢复${label}默认`}
      aria-hidden={!visible}
      tabIndex={visible ? 0 : -1}
      title={`恢复${label}默认`}
      onClick={onClick}
    >
      <ShellIcon name="undo" className="rwb-sp-inline-reset-icon" />
    </button>
  );
}

function AppearanceSettingsTab({
  appearanceFields,
  appearanceSync,
  onUpdateAppearance,
}: {
  appearanceFields: AppearanceChoice[];
  appearanceSync?: AppearanceSyncState;
  onUpdateAppearance?: SettingsWorkbenchProps['onUpdateAppearance'];
}) {
  const [appearance, setAppearance] = useState(readAppearanceState);
  const [extra, setExtra] = useState(readExtraAppearance);
  const [resetMessage, setResetMessage] = useState('');
  const contrastSyncTimerRef = useRef<number | null>(null);
  const glassSyncTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (contrastSyncTimerRef.current !== null) {
        window.clearTimeout(contrastSyncTimerRef.current);
      }
      if (glassSyncTimerRef.current !== null) {
        window.clearTimeout(glassSyncTimerRef.current);
      }
    };
  }, []);

  useEffect(() => {
    applyExtraAppearance(extra);
  }, [extra, appearance.themePreference]);

  useEffect(() => {
    const sync = () => setAppearance(readAppearanceState());
    sync();
    window.addEventListener('rwb-appearance-change', sync);
    return () => window.removeEventListener('rwb-appearance-change', sync);
  }, []);

  const api = (globalThis as { __RWB_APPEARANCE__?: AppearanceApiShape }).__RWB_APPEARANCE__;

  const updateTheme = (value: string) => {
    setResetMessage('');
    api?.controller?.setPreference?.(value);
    setAppearance(readAppearanceState());
    void onUpdateAppearance?.({ themePreference: value });
  };

  const updateDimension = (name: string, value: string) => {
    setResetMessage('');
    api?.appearance?.set?.(name, value);
    setAppearance(readAppearanceState());
    void onUpdateAppearance?.({ [name]: value });
  };

  const handleReset = () => {
    if (api?.resetDefaults) {
      api.resetDefaults();
    } else {
      api?.controller?.setPreference?.('system');
      api?.appearance?.reset?.();
    }
    const defaultExtra = {
      lightPreset: 'zinc',
      darkPreset: 'zinc',
      contrastPct: 0,
      glassTransparency: 100,
      uiFont: 'system',
      monoFont: 'sans',
      marketColor: 'cn',
      tabularNums: true,
    };
    setExtra(defaultExtra);
    applyExtraAppearance(defaultExtra);
    setAppearance(readAppearanceState());
    setResetMessage('');
    void onUpdateAppearance?.({ reset: true });
  };

  const updateContrastFromSlider = (pct: number) => {
    setExtra((prev) => ({ ...prev, contrastPct: pct }));
    const nextContrast = pct >= 75 ? 'high' : 'standard';
    if (contrastSyncTimerRef.current !== null) {
      window.clearTimeout(contrastSyncTimerRef.current);
    }
    contrastSyncTimerRef.current = window.setTimeout(() => {
      contrastSyncTimerRef.current = null;
      if (nextContrast !== appearance.contrast) {
        setResetMessage('');
        api?.appearance?.set?.('contrast', nextContrast);
        setAppearance(readAppearanceState());
      }
      void onUpdateAppearance?.({ contrast: nextContrast });
    }, 250);
  };

  const resolveGlassTier = (transparencyPct: number): 'liquid' | 'frosted' | 'solid' =>
    transparencyPct <= 0 ? 'solid' : transparencyPct >= 45 ? 'liquid' : 'frosted';

  const updateGlassFromSlider = (transparencyPct: number) => {
    setExtra((prev) => ({ ...prev, glassTransparency: transparencyPct }));
    const nextGlass = resolveGlassTier(transparencyPct);
    if (glassSyncTimerRef.current !== null) {
      window.clearTimeout(glassSyncTimerRef.current);
    }
    glassSyncTimerRef.current = window.setTimeout(() => {
      glassSyncTimerRef.current = null;
      if (nextGlass !== appearance.glass) {
        setResetMessage('');
        api?.appearance?.set?.('glass', nextGlass);
        setAppearance(readAppearanceState());
      }
      void onUpdateAppearance?.({ glass: nextGlass });
    }, 250);
  };

  const syncLabel =
    appearanceSync?.message ||
    (appearanceSync?.status === 'synced'
      ? '已同步当前账号外观偏好'
      : appearanceSync?.status === 'saving'
        ? '正在同步外观偏好…'
        : '当前仅保存在本机');

  const fieldDescriptions: Record<string, string> = {
    glass: '控制侧栏与浮层材质风格，推荐使用克制通透或纯色表面。',
    motion: '减少界面过渡动画以提升低功耗或专注阅读体验。',
    density: '调整卡片、表格与表单的留白间距。',
  };

  const hasCustomizedAppearance =
    appearance.themePreference !== 'system' ||
    appearance.fontScale !== 'default' ||
    appearance.contrast !== 'standard' ||
    extra.lightPreset !== 'zinc' ||
    extra.darkPreset !== 'zinc' ||
    extra.contrastPct !== 0 ||
    extra.glassTransparency !== 100 ||
    extra.uiFont !== 'system' ||
    extra.monoFont !== 'sans' ||
    extra.marketColor !== 'cn' ||
    !extra.tabularNums;

  const glassField = appearanceFields.find((f) => f.name === 'glass');
  const densityField = appearanceFields.find((f) => f.name === 'density');
  const motionField = appearanceFields.find((f) => f.name === 'motion');

  return (
    <div className="rwb-settings-stack">
      <div className="workbench-appearance rwb-sp-group">
        <div className="rwb-sp-group-header">
          <div className="rwb-sp-title-with-reset">
            <h2 className="rwb-sp-group-title">配色模式</h2>
            <FieldResetButton
              visible={appearance.themePreference !== 'system'}
              label="配色模式"
              onClick={() => updateTheme('system')}
            />
          </div>
          <div className="rwb-card-actions">
            <span
              className="rwb-sr-only rwb-appearance-sync"
              data-appearance-sync-status={appearanceSync?.status || 'local'}
              role="status"
              aria-live="polite"
            >
              {syncLabel}
            </span>
            <button
              type="button"
              className="rwb-sp-reset-all-btn"
              data-appearance-reset=""
              disabled={!hasCustomizedAppearance}
              onClick={handleReset}
            >
              <ShellIcon name="undo" className="rwb-sp-inline-reset-icon" />
              <span>恢复默认外观</span>
            </button>
          </div>
        </div>

        <div className="rwb-sp-mode-grid appearance-settings" role="radiogroup" aria-label="配色模式">
          {THEME_OPTIONS.map(([value, label]) => {
            const active = appearance.themePreference === value;
            return (
              <label
                key={value}
                className={`rwb-sp-mode-card${active ? ' is-active' : ''}`}
              >
                <input
                  type="radio"
                  name="appearance-theme"
                  value={value}
                  data-theme-option=""
                  checked={active}
                  onChange={() => updateTheme(value)}
                />
                <div className={`rwb-sp-mode-preview is-${value}`} aria-hidden="true">
                  <div className="rwb-sp-mode-rail">
                    <span className="rwb-sp-mode-pill" />
                    <span className="rwb-sp-mode-line" />
                    <span className="rwb-sp-mode-line short" />
                  </div>
                  <div className="rwb-sp-mode-canvas">
                    <div className="rwb-sp-mode-top-row">
                      <span className="rwb-sp-mode-tag" />
                      <div className="rwb-sp-mode-mini-card">
                        <span />
                        <span />
                        <span />
                      </div>
                    </div>
                    <div className="rwb-sp-mode-lines">
                      <span />
                      <span className="short" />
                    </div>
                    <div className="rwb-sp-mode-composer">
                      <span className="rwb-sp-mode-composer-line" />
                      <span className="rwb-sp-mode-composer-dot" />
                    </div>
                  </div>
                </div>
                <span className="rwb-sp-mode-label">{label}</span>
              </label>
            );
          })}
        </div>
      </div>

      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <div className="rwb-sp-title-with-reset">
            <h2 className="rwb-sp-group-title">主题</h2>
            <FieldResetButton
              visible={extra.lightPreset !== 'zinc' || extra.darkPreset !== 'zinc'}
              label="主题"
              onClick={() => setExtra((prev) => ({ ...prev, lightPreset: 'zinc', darkPreset: 'zinc' }))}
            />
          </div>
        </div>
        <div className="rwb-sp-theme-grid" role="group" aria-label="主题">
          {THEME_PRESET_OPTIONS.map((item) => {
            const lightRing = extra.lightPreset === item.id;
            const darkRing = extra.darkPreset === item.id;
            const active = lightRing || darkRing;
            return (
              <div
                key={item.id}
                role="button"
                tabIndex={0}
                className={`rwb-sp-theme-card${active ? ' is-active' : ''}`}
                data-theme-card={item.id}
                onClick={() =>
                  setExtra((prev) => ({ ...prev, lightPreset: item.id, darkPreset: item.id }))
                }
                onKeyDown={(event) => {
                  if (event.key === 'Enter' || event.key === ' ') {
                    event.preventDefault();
                    setExtra((prev) => ({ ...prev, lightPreset: item.id, darkPreset: item.id }));
                  }
                }}
              >
                <div className="rwb-sp-orb-pair">
                  <button
                    type="button"
                    className={`rwb-sp-orb-wrap${lightRing ? ' is-ring' : ''}`}
                    aria-label={`${item.label} 浅色主题`}
                    aria-pressed={lightRing}
                    title={`浅色模式使用 ${item.label}`}
                    onClick={(event) => {
                      event.stopPropagation();
                      setExtra((prev) => ({ ...prev, lightPreset: item.id }));
                    }}
                  >
                    <ThemeOrbSvg id={item.id} mode="light" stops={item.lightStops} ring={lightRing} />
                    {lightRing ? (
                      <span className="rwb-sp-orb-badge">
                        <ShellIcon name="sun" className="rwb-sp-orb-badge-icon" />
                      </span>
                    ) : null}
                  </button>
                  <button
                    type="button"
                    className={`rwb-sp-orb-wrap${darkRing ? ' is-ring' : ''}`}
                    aria-label={`${item.label} 深色主题`}
                    aria-pressed={darkRing}
                    title={`深色模式使用 ${item.label}`}
                    onClick={(event) => {
                      event.stopPropagation();
                      setExtra((prev) => ({ ...prev, darkPreset: item.id }));
                    }}
                  >
                    <ThemeOrbSvg id={item.id} mode="dark" stops={item.darkStops} ring={darkRing} />
                    {darkRing ? (
                      <span className="rwb-sp-orb-badge">
                        <ShellIcon name="moon" className="rwb-sp-orb-badge-icon" />
                      </span>
                    ) : null}
                  </button>
                </div>
                <div className="rwb-sp-theme-card-footer">
                  <span>{item.label}</span>
                </div>
              </div>
            );
          })}
        </div>
      </div>

      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <h2 className="rwb-sp-group-title">界面</h2>
        </div>
        <div className="rwb-sp-card">
          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <div className="rwb-sp-title-with-reset">
                <label className="rwb-sp-row-title" htmlFor="appearance-contrast-slider">
                  对比度
                </label>
                <FieldResetButton
                  visible={extra.contrastPct !== 0}
                  label="对比度"
                  onClick={() => updateContrastFromSlider(0)}
                />
              </div>
            </div>
            <div className="rwb-sp-row-control rwb-sp-slider-control">
              <span className="rwb-sp-slider-pill">{extra.contrastPct}%</span>
              <input
                id="appearance-contrast-slider"
                type="range"
                min={0}
                max={100}
                step={1}
                className="rwb-sp-slider"
                style={{ '--slider-pct': `${extra.contrastPct}%` } as Record<string, string>}
                value={extra.contrastPct}
                onDoubleClick={() => updateContrastFromSlider(0)}
                onChange={(event) => {
                  updateContrastFromSlider(Number(event.target.value));
                }}
              />
            </div>
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <div className="rwb-sp-title-with-reset">
                <label className="rwb-sp-row-title" htmlFor="appearance-glass-opacity-slider">
                  透明度
                </label>
                <FieldResetButton
                  visible={extra.glassTransparency !== 100}
                  label="透明度"
                  onClick={() => updateGlassFromSlider(100)}
                />
              </div>
            </div>
            <div className="rwb-sp-row-control rwb-sp-slider-control">
              <span className="rwb-sp-slider-pill">{extra.glassTransparency}%</span>
              <input
                id="appearance-glass-opacity-slider"
                type="range"
                min={0}
                max={100}
                step={1}
                className="rwb-sp-slider"
                style={{ '--slider-pct': `${extra.glassTransparency}%` } as Record<string, string>}
                value={extra.glassTransparency}
                onDoubleClick={() => updateGlassFromSlider(100)}
                onChange={(event) => {
                  updateGlassFromSlider(Number(event.target.value));
                }}
              />
            </div>
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <div className="rwb-sp-title-with-reset">
                <span className="rwb-sp-row-title">涨跌配色</span>
                <FieldResetButton
                  visible={extra.marketColor !== 'cn'}
                  label="涨跌配色"
                  onClick={() => setExtra((prev) => ({ ...prev, marketColor: 'cn' }))}
                />
              </div>
            </div>
            <div className="rwb-sp-row-control">
              <SettingsSelect
                id="appearance-marketColor"
                name="marketColor"
                label="涨跌配色"
                value={extra.marketColor}
                options={MARKET_COLOR_OPTIONS}
                onChange={(value) => setExtra((prev) => ({ ...prev, marketColor: value }))}
              />
            </div>
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <div className="rwb-sp-title-with-reset">
                <span className="rwb-sp-row-title">等宽数字对齐</span>
                <FieldResetButton
                  visible={!extra.tabularNums}
                  label="等宽数字对齐"
                  onClick={() => setExtra((prev) => ({ ...prev, tabularNums: true }))}
                />
              </div>
            </div>
            <div className="rwb-sp-row-control">
              <ToggleSwitch
                checked={extra.tabularNums}
                label="等宽数字对齐"
                onChange={(event) => setExtra((prev) => ({ ...prev, tabularNums: event.target.checked }))}
              />
            </div>
          </div>

        </div>
        {glassField ? (
          <select
            id={`appearance-${glassField.name}`}
            className="rwb-sr-only"
            tabIndex={-1}
            aria-hidden="true"
            data-appearance-option={glassField.name}
            value={appearance[glassField.name]}
            onChange={(event) => updateDimension(glassField.name, event.target.value)}
          >
            {glassField.choices.map(([value, title]) => (
              <option key={value} value={value}>
                {title}
              </option>
            ))}
          </select>
        ) : null}
        {densityField ? (
          <select
            id={`appearance-${densityField.name}`}
            className="rwb-sr-only"
            tabIndex={-1}
            aria-hidden="true"
            data-appearance-option={densityField.name}
            value={appearance[densityField.name]}
            onChange={(event) => updateDimension(densityField.name, event.target.value)}
          >
            {densityField.choices.map(([value, title]) => (
              <option key={value} value={value}>
                {title}
              </option>
            ))}
          </select>
        ) : null}
        {motionField ? (
          <select
            id={`appearance-${motionField.name}`}
            className="rwb-sr-only"
            tabIndex={-1}
            aria-hidden="true"
            data-appearance-option={motionField.name}
            value={appearance[motionField.name]}
            onChange={(event) => updateDimension(motionField.name, event.target.value)}
          >
            {motionField.choices.map(([value, title]) => (
              <option key={value} value={value}>
                {title}
              </option>
            ))}
          </select>
        ) : null}
      </div>

      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <h2 className="rwb-sp-group-title">字体排版</h2>
        </div>
        <div className="rwb-sp-card">
          <div className="rwb-sp-row rwb-sp-row-stacked">
            <div className="rwb-sp-row-top">
              <div className="rwb-sp-row-copy">
                <div className="rwb-sp-title-with-reset">
                  <span className="rwb-sp-row-title">界面字体</span>
                  <FieldResetButton
                    visible={extra.uiFont !== 'system' || appearance.fontScale !== 'default'}
                    label="界面字体"
                    onClick={() => {
                      setExtra((prev) => ({ ...prev, uiFont: 'system' }));
                      updateDimension('fontScale', 'default');
                    }}
                  />
                </div>
                <span className="rwb-sp-row-desc">表格数字与代码以外的界面正文与标题字体。</span>
              </div>
              <div className="rwb-sp-row-control">
                <SettingsSelect
                  id="appearance-uiFont"
                  name="uiFont"
                  label="界面字体"
                  value={extra.uiFont}
                  options={UI_FONT_OPTIONS}
                  onChange={(value) => setExtra((prev) => ({ ...prev, uiFont: value }))}
                />
                <SettingsSelect
                  id="appearance-fontScale"
                  name="fontScale"
                  label="字体缩放"
                  value={appearance.fontScale}
                  options={FONT_SCALE_OPTIONS.map((opt) => [opt.value, opt.label] as const)}
                  onChange={(value) => updateDimension('fontScale', value)}
                />
              </div>
            </div>
            <div
              className="rwb-sp-font-preview"
              style={{ fontFamily: UI_FONT_MAP[extra.uiFont] || UI_FONT_MAP.system }}
            >
              结合 DataHub 财务快照与研究框架，持续跟踪核心标的估值分位与资金共振信号。
            </div>
          </div>

          <div className="rwb-sp-row rwb-sp-row-stacked">
            <div className="rwb-sp-row-top">
              <div className="rwb-sp-row-copy">
                <div className="rwb-sp-title-with-reset">
                  <span className="rwb-sp-row-title">数字与行情字体</span>
                  <FieldResetButton
                    visible={extra.monoFont !== 'sans'}
                    label="数字与行情字体"
                    onClick={() => setExtra((prev) => ({ ...prev, monoFont: 'sans' }))}
                  />
                </div>
                <span className="rwb-sp-row-desc">行情报价、代码、财务数字与 KPI（默认无衬线等宽对齐，代码块独立使用 SF Mono）。</span>
              </div>
              <div className="rwb-sp-row-control">
                <SettingsSelect
                  id="appearance-monoFont"
                  name="monoFont"
                  label="数字与行情字体"
                  value={extra.monoFont}
                  options={MONO_FONT_OPTIONS}
                  onChange={(value) => setExtra((prev) => ({ ...prev, monoFont: value }))}
                />
              </div>
            </div>
            <div
              className="rwb-sp-font-preview is-mono"
              style={{ fontFamily: MONO_FONT_MAP[extra.monoFont] || MONO_FONT_MAP.sans }}
            >
              <span>
                600519.SH  1,528.40  <strong className="positive">+1.84%</strong>  PE(TTM) 21.6x
              </span>
              <span>
                000300.SH  3,912.05  <strong className="negative">-0.42%</strong>  VOL 284.5B
              </span>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

const DEFAULT_HOME_OPTIONS = [
  ['#/fingpt?view=ask', 'FinGPT'],
  ['#/market', '市场'],
  ['#/assets/search', '资产'],
  ['#/intel/discovery', '情报'],
  ['#/frameworks', '逻辑'],
  ['#/simulation/macro', '策略'],
  ['#/reports', '报告'],
  ['#/delivery', '成果'],
  ['#/topics', '专题'],
  ['#/skills', '能力'],
] as const;

const LEGACY_DEFAULT_HOME_MAP: Record<string, string> = {
  '#/today': '#/market',
  '#/assets': '#/assets/search',
  '#/simulation/etf': '#/simulation/macro',
  '#/fingpt': '#/fingpt?view=ask',
};

const GENERAL_PREFS_DEFAULT = {
  defaultHome: '#/market',
  rememberLastPage: true,
  sidebarDefaultExpanded: true,
  inAppNotice: true,
  confirmDelete: true,
};

function normalizeDefaultHomeValue(raw?: string | null): string {
  const trimmed = String(raw || '').trim();
  if (!trimmed) return GENERAL_PREFS_DEFAULT.defaultHome;
  const mapped = LEGACY_DEFAULT_HOME_MAP[trimmed] || trimmed;
  return DEFAULT_HOME_OPTIONS.some(([val]) => val === mapped)
    ? mapped
    : GENERAL_PREFS_DEFAULT.defaultHome;
}

function readGeneralPrefs() {
  try {
    return {
      defaultHome: normalizeDefaultHomeValue(localStorage.getItem('rwb_default_home')),
      rememberLastPage: localStorage.getItem('rwb_remember_last_page') !== 'off',
      sidebarDefaultExpanded: localStorage.getItem('rwb_sidebar_default_expanded') !== 'off',
      inAppNotice: localStorage.getItem('rwb_in_app_notice') !== 'off',
      confirmDelete: localStorage.getItem('rwb_confirm_delete') !== 'off',
    };
  } catch {
    return { ...GENERAL_PREFS_DEFAULT };
  }
}

function GeneralSettingsTab({
  account,
}: {
  account: SettingsWorkbenchProps['account'];
  discoveryTracking: DiscoveryTrackingDiagnostic;
  onRefreshDiscoveryTracking?: () => void;
  onControlDiscoveryTracking?: SettingsWorkbenchProps['onControlDiscoveryTracking'];
  runtime: RuntimeDiagnosticData | null;
  runtimeRefreshedAt?: string;
  runtimeRefreshPending?: boolean;
  runtimeRefreshError?: string;
  runtimeRefreshErrorCode?: string;
  runtimeRefreshErrorStatus?: number | null;
  onRefreshRuntime?: () => void;
}) {
  const [prefs, setPrefs] = useState(readGeneralPrefs);
  const [cacheNotice, setCacheNotice] = useState('');

  const persistPrefs = (next: typeof GENERAL_PREFS_DEFAULT) => {
    try {
      localStorage.setItem('rwb_default_home', next.defaultHome);
      localStorage.setItem('rwb_remember_last_page', next.rememberLastPage ? 'on' : 'off');
      localStorage.setItem('rwb_sidebar_default_expanded', next.sidebarDefaultExpanded ? 'on' : 'off');
      localStorage.setItem('rwb_in_app_notice', next.inAppNotice ? 'on' : 'off');
      localStorage.setItem('rwb_confirm_delete', next.confirmDelete ? 'on' : 'off');
      const currentAccount = readAccountPreferences(account?.username || undefined);
      saveAccountPreferences({
        ...currentAccount,
        startup: {
          ...currentAccount.startup,
          mode: next.rememberLastPage ? 'restore_last' : 'default',
          defaultHome: next.defaultHome,
          restoreLastView: next.rememberLastPage,
        },
      });
    } catch {
      // ignore storage errors
    }
  };

  const updatePref = <K extends keyof typeof GENERAL_PREFS_DEFAULT>(
    key: K,
    value: (typeof GENERAL_PREFS_DEFAULT)[K],
  ) => {
    setPrefs((prev) => {
      const next = { ...prev, [key]: value };
      persistPrefs(next);
      return next;
    });
  };

  const isGeneralCustomized =
    prefs.defaultHome !== GENERAL_PREFS_DEFAULT.defaultHome ||
    prefs.rememberLastPage !== GENERAL_PREFS_DEFAULT.rememberLastPage ||
    prefs.sidebarDefaultExpanded !== GENERAL_PREFS_DEFAULT.sidebarDefaultExpanded ||
    prefs.inAppNotice !== GENERAL_PREFS_DEFAULT.inAppNotice ||
    prefs.confirmDelete !== GENERAL_PREFS_DEFAULT.confirmDelete;

  const resetGeneralPrefs = () => {
    const next = { ...GENERAL_PREFS_DEFAULT };
    setPrefs(next);
    persistPrefs(next);
  };

  const clearUiCache = () => {
    try {
      const keepPrefixes = [
        'rwb_theme_',
        'rwb_contrast_',
        'rwb_glass_',
        'rwb_ui_font',
        'rwb_mono_font',
        'rwb_market_color',
        'rwb_tabular_nums',
        'rwb.appearance.',
        'research-web.appearance.',
        'rwb_default_home',
        'rwb_remember_last_page',
        'rwb.account_prefs.v1.',
        'rwb_sidebar_default_expanded',
        'rwb_in_app_notice',
        'rwb_confirm_delete',
        'rwb-chart-presets-',
        'rwb.harness.bridge.',
        'rwb.harness_bridge.',
        'rwb.skill_usage.',
      ];
      const keysToRemove: string[] = [];
      for (let i = 0; i < localStorage.length; i += 1) {
        const k = localStorage.key(i);
        if (!k) continue;
        if (!keepPrefixes.some((p) => k.startsWith(p))) {
          keysToRemove.push(k);
        }
      }
      keysToRemove.forEach((k) => localStorage.removeItem(k));
      sessionStorage.clear();
      setCacheNotice(
        keysToRemove.length > 0
          ? `已清理 ${keysToRemove.length} 项本地界面缓存（保留外观、图表方案与所有连接凭据）。`
          : '当前无多余界面缓存，已清空会话临时状态。',
      );
    } catch {
      setCacheNotice('清理本地缓存失败，请检查浏览器存储权限。');
    }
  };

  return (
    <div className="rwb-settings-stack">
      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <h2 className="rwb-sp-group-title">工作台</h2>
        </div>
        <div className="rwb-sp-card">
          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">默认首页</span>
              <span className="rwb-sp-row-desc">打开工作台时默认进入的一级研究视图。</span>
            </div>
            <div className="rwb-sp-row-control">
              <SettingsSelect
                id="general-default-home"
                name="defaultHome"
                label="默认首页"
                value={prefs.defaultHome}
                options={DEFAULT_HOME_OPTIONS}
                onChange={(value) => updatePref('defaultHome', value)}
              />
            </div>
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">记住上次访问页面</span>
              <span className="rwb-sp-row-desc">重新打开工作台时自动回到上次离开的视图（优先于默认首页）。</span>
            </div>
            <div className="rwb-sp-row-control">
              <ToggleSwitch
                id="general-remember-last-page"
                label=""
                checked={prefs.rememberLastPage}
                onChange={(event) => updatePref('rememberLastPage', event.target.checked)}
              />
            </div>
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">默认展开二级侧边栏</span>
              <span className="rwb-sp-row-desc">进入市场、资产、情报等模块时默认保持二级导航展开。</span>
            </div>
            <div className="rwb-sp-row-control">
              <ToggleSwitch
                id="general-sidebar-expanded"
                label=""
                checked={prefs.sidebarDefaultExpanded}
                onChange={(event) => updatePref('sidebarDefaultExpanded', event.target.checked)}
              />
            </div>
          </div>
        </div>
      </div>

      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <h2 className="rwb-sp-group-title">交互与提示</h2>
        </div>
        <div className="rwb-sp-card">
          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">应用内通知</span>
              <span className="rwb-sp-row-desc">数据刷新、研究任务或策略回测完成时在页面内提示。</span>
            </div>
            <div className="rwb-sp-row-control">
              <ToggleSwitch
                id="general-in-app-notice"
                label=""
                checked={prefs.inAppNotice}
                onChange={(event) => updatePref('inAppNotice', event.target.checked)}
              />
            </div>
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">删除前确认</span>
              <span className="rwb-sp-row-desc">删除观察池标的、研究记录或交付渠道前弹出确认。</span>
            </div>
            <div className="rwb-sp-row-control">
              <ToggleSwitch
                id="general-confirm-delete"
                label=""
                checked={prefs.confirmDelete}
                onChange={(event) => updatePref('confirmDelete', event.target.checked)}
              />
            </div>
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">常用快捷键</span>
              <span className="rwb-sp-row-desc">在工作台与设置中心内可直接使用的键盘快捷操作。</span>
            </div>
            <div className="rwb-sp-kbd-list" aria-label="常用快捷键">
              <span className="rwb-sp-kbd-chip"><kbd>/</kbd> 搜设置</span>
              <span className="rwb-sp-kbd-chip"><kbd>⌘K</kbd> 全局搜索</span>
              <span className="rwb-sp-kbd-chip"><kbd>Esc</kbd> 关闭弹窗</span>
            </div>
          </div>
        </div>
      </div>

      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <h2 className="rwb-sp-group-title">本地数据与重置</h2>
        </div>
        <div className="rwb-sp-card">
          {cacheNotice ? (
            <div className="rwb-sp-substatus is-live">
              <span className="rwb-sp-dot is-live" aria-hidden="true" />
              <span>{cacheNotice}</span>
            </div>
          ) : null}
          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">清理界面缓存</span>
              <span className="rwb-sp-row-desc">清除浏览器内临时筛选与折叠缓存，不影响数据源、模型凭据与历史数据。</span>
            </div>
            <button type="button" className="rwb-sp-btn" onClick={clearUiCache}>
              清理缓存
            </button>
          </div>
          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">恢复默认通用设置</span>
              <span className="rwb-sp-row-desc">将默认首页、侧边栏与交互提示还原为出厂默认值。</span>
            </div>
            <button
              type="button"
              className="rwb-sp-btn"
              disabled={!isGeneralCustomized}
              onClick={resetGeneralPrefs}
            >
              恢复默认
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

function AccountSettingsTab({
  account,
}: {
  account: NonNullable<SettingsWorkbenchProps['account']>;
}) {
  const basePath = (globalThis as { __RWB_BASE_PATH__?: string }).__RWB_BASE_PATH__ || '';
  const [signingOut, setSigningOut] = useState(false);
  const [actionError, setActionError] = useState('');
  const [actionNotice, setActionNotice] = useState('');
  const [pwOpen, setPwOpen] = useState(false);
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [pwBusy, setPwBusy] = useState(false);
  const [revokeBusy, setRevokeBusy] = useState(false);
  const [sessionsRefreshTick, setSessionsRefreshTick] = useState(0);
  const [mcpEnabled, setMcpEnabled] = useState(account.mcp_readonly_enabled === true);
  const [stats, setStats] = useState<{
    loading: boolean;
    activeSessions: number | null;
  }>({
    loading: true,
    activeSessions: null,
  });

  const initial = Array.from(String(account.username || 'A'))[0]?.toLocaleUpperCase() || 'A';
  const roleLabel = account.role === 'admin' ? '管理员' : '普通用户';

  useEffect(() => {
    let alive = true;
    const loadStats = async () => {
      try {
        const res = await fetch(`${basePath}/api/server/me`, { credentials: 'same-origin' });
        const meData = res.ok ? await res.json() : null;
        if (!alive) return;
        if (typeof meData?.mcp_readonly_enabled === 'boolean') {
          setMcpEnabled(meData.mcp_readonly_enabled);
        }
        setStats({
          loading: false,
          activeSessions:
            typeof meData?.active_sessions === 'number' ? meData.active_sessions : 1,
        });
      } catch {
        if (!alive) return;
        setStats({ loading: false, activeSessions: 1 });
      }
    };
    void loadStats();
    return () => {
      alive = false;
    };
  }, [basePath]);

  const handleLogout = async () => {
    if (signingOut) return;
    setSigningOut(true);
    setActionError('');
    try {
      const res = await fetch(`${basePath}/api/server/logout`, {
        method: 'POST',
        credentials: 'same-origin',
      });
      if (!res.ok && res.status !== 401) throw new Error('退出登录失败，请重试。');
      try {
        sessionStorage.removeItem('rwb.bridge-landing.v1');
      } catch {
        // Ignore storage restrictions.
      }
      globalThis.location?.assign?.(`${basePath}/auth`);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '退出登录失败，请重试。');
      setSigningOut(false);
    }
  };

  const handlePasswordSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (pwBusy) return;
    setActionError('');
    setActionNotice('');
    if (!currentPassword) {
      setActionError('请输入当前密码。');
      return;
    }
    if (newPassword.length < 8) {
      setActionError('新密码至少需要 8 个字符。');
      return;
    }
    if (newPassword !== confirmPassword) {
      setActionError('两次输入的新密码不一致。');
      return;
    }
    setPwBusy(true);
    try {
      const res = await fetch(`${basePath}/api/server/me/password`, {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          current_password: currentPassword,
          new_password: newPassword,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        const code = data?.error?.code || data?.code || '';
        throw new Error(
          code === 'invalid_credentials'
            ? '当前密码不正确。'
            : data?.error?.message || '修改密码失败，请重试。',
        );
      }
      setPwOpen(false);
      const revoked = Number(data?.revoked_sessions || 0);
      setActionNotice(
        revoked > 0
          ? `密码已更新，并已撤销 ${revoked} 个其他设备的登录会话。`
          : '密码已更新，当前设备保持登录状态。',
      );
      setStats((prev) => ({ ...prev, activeSessions: 1 }));
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '修改密码失败，请重试。');
    } finally {
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
      setPwBusy(false);
    }
  };

  const handleRevokeOthers = async () => {
    if (revokeBusy) return;
    setRevokeBusy(true);
    setActionError('');
    setActionNotice('');
    try {
      const res = await fetch(`${basePath}/api/server/me/sessions/revoke-others`, {
        method: 'POST',
        credentials: 'same-origin',
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data?.error?.message || '撤销其他会话失败，请重试。');
      const revoked = Number(data?.revoked || 0);
      setStats((prev) => ({
        ...prev,
        activeSessions: typeof data?.active_sessions === 'number' ? data.active_sessions : 1,
      }));
      setSessionsRefreshTick((n) => n + 1);
      setActionNotice(
        revoked > 0 ? `已撤销 ${revoked} 个其他设备的登录会话。` : '当前仅有本设备在线，无需撤销其他会话。',
      );
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '撤销其他会话失败，请重试。');
    } finally {
      setRevokeBusy(false);
    }
  };

  const handleTerminalCountChange = useCallback((count: number) => {
    setStats((prev) =>
      prev.loading === false && prev.activeSessions === count
        ? prev
        : { ...prev, loading: false, activeSessions: count },
    );
  }, []);

  return (
    <div className="rwb-settings-stack" data-settings-account-tab="true">
      {actionError ? (
        <StatusBanner tone="danger" title="操作未完成">
          {actionError}
        </StatusBanner>
      ) : null}
      {actionNotice ? (
        <StatusBanner tone="success" title="已完成">
          {actionNotice}
        </StatusBanner>
      ) : null}

      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <h2 className="rwb-sp-group-title">账号与安全</h2>
        </div>
        <div className="rwb-sp-card">
          <div className="rwb-sp-row">
            <div className="rwb-sp-account-identity">
              <span className="rwb-sp-account-avatar" aria-hidden="true">
                {initial}
              </span>
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-title rwb-sp-account-name-line">
                  <span>{account.username}</span>
                  <span className="rwb-sp-status-pill is-configured">{roleLabel}</span>
                </span>
                <span className="rwb-sp-row-desc">
                  当前登录账号{account.primary ? ' · 原常驻实例主账号' : ''}
                </span>
              </div>
            </div>
            <div className="rwb-sp-row-control">
              <button
                type="button"
                className="rwb-sp-btn is-danger"
                disabled={signingOut}
                onClick={() => void handleLogout()}
              >
                {signingOut ? '退出中…' : '退出登录'}
              </button>
            </div>
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">登录密码</span>
              <span className="rwb-sp-row-desc">
                支持自助修改当前账号密码（至少 8 位），保存后自动撤销其他设备登录。
              </span>
            </div>
            <div className="rwb-sp-row-control">
              <button
                type="button"
                className="rwb-sp-btn"
                onClick={() => {
                  setPwOpen((prev) => !prev);
                  setActionError('');
                  setActionNotice('');
                }}
              >
                {pwOpen ? '收起' : '修改密码'}
              </button>
            </div>
          </div>

          {pwOpen ? (
            <form
              className="rwb-sp-subpanel rwb-sp-account-pw-form"
              onSubmit={(e) => void handlePasswordSubmit(e)}
            >
              <div className="rwb-sp-row">
                <div className="rwb-sp-row-copy">
                  <span className="rwb-sp-row-title">当前密码</span>
                  <span className="rwb-sp-row-desc">验证当前账号身份后才允许更新。</span>
                </div>
                <div className="rwb-sp-row-control">
                  <input
                    type="password"
                    className="rwb-sp-input rwb-sp-account-pw-input"
                    aria-label="当前密码"
                    autoComplete="current-password"
                    value={currentPassword}
                    disabled={pwBusy}
                    onChange={(e) => setCurrentPassword(e.target.value)}
                    placeholder="输入当前密码"
                    required
                  />
                </div>
              </div>
              <div className="rwb-sp-row">
                <div className="rwb-sp-row-copy">
                  <span className="rwb-sp-row-title">新密码</span>
                  <span className="rwb-sp-row-desc">至少 8 个字符，保存后仅本地哈希存储。</span>
                </div>
                <div className="rwb-sp-row-control">
                  <input
                    type="password"
                    className="rwb-sp-input rwb-sp-account-pw-input"
                    aria-label="新密码"
                    autoComplete="new-password"
                    minLength={8}
                    maxLength={1024}
                    value={newPassword}
                    disabled={pwBusy}
                    onChange={(e) => setNewPassword(e.target.value)}
                    placeholder="输入至少 8 位新密码"
                    required
                  />
                </div>
              </div>
              <div className="rwb-sp-row">
                <div className="rwb-sp-row-copy">
                  <span className="rwb-sp-row-title">确认新密码</span>
                  <span className="rwb-sp-row-desc">再次输入新密码以避免拼写错误。</span>
                </div>
                <div className="rwb-sp-row-control">
                  <input
                    type="password"
                    className="rwb-sp-input rwb-sp-account-pw-input"
                    aria-label="确认新密码"
                    autoComplete="new-password"
                    minLength={8}
                    maxLength={1024}
                    value={confirmPassword}
                    disabled={pwBusy}
                    onChange={(e) => setConfirmPassword(e.target.value)}
                    placeholder="再次输入新密码"
                    required
                  />
                </div>
              </div>
              <div className="rwb-sp-row rwb-sp-account-pw-footer">
                <div className="rwb-sp-account-pw-actions">
                  <button
                    type="button"
                    className="rwb-sp-btn"
                    disabled={pwBusy}
                    onClick={() => {
                      setPwOpen(false);
                      setCurrentPassword('');
                      setNewPassword('');
                      setConfirmPassword('');
                    }}
                  >
                    取消
                  </button>
                  <button type="submit" className="rwb-sp-btn is-primary" disabled={pwBusy}>
                    {pwBusy ? '保存中…' : '保存新密码'}
                  </button>
                </div>
              </div>
            </form>
          ) : null}

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">登录设备</span>
              <span className="rwb-sp-row-desc">
                {stats.loading
                  ? '正在读取在线设备数…'
                  : `当前在线 ${stats.activeSessions ?? 1} 台设备 · 支持随时撤销其他设备的登录会话。`}
              </span>
            </div>
            <div className="rwb-sp-row-control">
              <button
                type="button"
                className="rwb-sp-btn"
                disabled={revokeBusy}
                onClick={() => void handleRevokeOthers()}
              >
                {revokeBusy ? '处理中…' : '撤销其他设备'}
              </button>
            </div>
          </div>

          {account.role === 'admin' ? (
            <div className="rwb-sp-row">
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-title">成员与权限管理</span>
                <span className="rwb-sp-row-desc">
                  邀请新成员、停用账号或重置其他用户的登录密码。
                </span>
              </div>
              <div className="rwb-sp-row-control">
                <a className="rwb-sp-btn" href="#/settings/users">
                  前往用户管理
                </a>
              </div>
            </div>
          ) : null}
        </div>
      </div>

      <AccessTerminalsPanel
        refreshTick={sessionsRefreshTick}
        onCountChange={handleTerminalCountChange}
      />

      <LocalDataBridgeSection
        mcpEnabled={mcpEnabled}
        allowMcpHarness={account.permissions?.allow_mcp_harness}
        refreshTick={0}
        showRefreshButton
        compactBridgeLink={!account.primary}
      />
    </div>
  );
}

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

function prefetchModelProfiles() {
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

function ModelSettingsTab({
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

function TabbitCliCard({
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

function validateSafeEndpoint(raw: string): string {
  const value = raw.trim();
  if (!value) return '请填写交付地址';
  let parsed: URL;
  try {
    parsed = new URL(value);
  } catch {
    return '交付地址不是合法 URL';
  }
  if (parsed.username || parsed.password || parsed.hash) {
    return '交付地址不允许包含账号密码或 # 片段';
  }
  const host = parsed.hostname.replace(/^\[|\]$/g, '');
  const isLoopback = host === '127.0.0.1' || host === '::1';
  if (parsed.protocol !== 'https:' && !(parsed.protocol === 'http:' && isLoopback)) {
    return '交付地址必须使用 HTTPS 或字面 loopback IP（127.0.0.1 / [::1]）';
  }
  return '';
}

function validatePlainMailbox(value: string): boolean {
  const trimmed = value.trim();
  if (!trimmed || /[\s<>(),;:"'\\]/.test(trimmed)) return false;
  const parts = trimmed.split('@');
  return parts.length === 2 && parts[0].length > 0 && parts[1].includes('.');
}

const CHANNEL_KIND_META: Record<string, { label: string; icon?: string; svgIcon?: string; tone: string }> = {
  feishu: { label: '飞书机器人', icon: '/static/icons/sources/channel_feishu.png', tone: 'blue' },
  feishu_app: { label: '飞书自建应用（单聊）', icon: '/static/icons/sources/channel_feishu.png', tone: 'blue' },
  wecom: { label: '企业微信机器人', icon: '/static/icons/sources/channel_wecom.png', tone: 'blue' },
  dingtalk: { label: '钉钉机器人', icon: '/static/icons/sources/channel_dingtalk.png', tone: 'blue' },
  smtp: { label: 'SMTP 邮件', svgIcon: 'send', tone: 'teal' },
  webhook: { label: '签名 Webhook', svgIcon: 'network', tone: 'violet' },
};

const CHIP_ALGO_OPTIONS = [
  ['triangle', '三角分布'],
  ['uniform', '均匀分布'],
] as const;

function NotificationChannelsTab({
  deliveryChannels,
  onSaveDeliveryChannel,
  onDeleteDeliveryChannel,
  onTestDeliveryChannel,
}: {
  deliveryChannels: SettingsWorkbenchProps['deliveryChannels'];
  onSaveDeliveryChannel?: SettingsWorkbenchProps['onSaveDeliveryChannel'];
  onDeleteDeliveryChannel?: SettingsWorkbenchProps['onDeleteDeliveryChannel'];
  onTestDeliveryChannel?: SettingsWorkbenchProps['onTestDeliveryChannel'];
}) {
  const [editorOpen, setEditorOpen] = useState(false);
  const [editingId, setEditingId] = useState<string>('');
  const [channelName, setChannelName] = useState('');
  const [channelKind, setChannelKind] = useState<DeliveryChannelItem['kind']>('feishu');
  const [channelEnabled, setChannelEnabled] = useState(true);
  const [endpoint, setEndpoint] = useState('');
  const [feishuAppId, setFeishuAppId] = useState('');
  const [feishuReceiveId, setFeishuReceiveId] = useState('');
  const [feishuReceiveIdType, setFeishuReceiveIdType] = useState<'open_id' | 'user_id' | 'chat_id'>('open_id');
  const [smtpHost, setSmtpHost] = useState('');
  const [smtpPort, setSmtpPort] = useState('587');
  const [smtpUsername, setSmtpUsername] = useState('');
  const [sender, setSender] = useState('');
  const [recipients, setRecipients] = useState('');
  const [secret, setSecret] = useState('');
  const [channelFeedback, setChannelFeedback] = useState<{ tone: 'success' | 'danger'; text: string } | null>(null);
  const [channelFieldErrors, setChannelFieldErrors] = useState<Record<string, string>>({});
  const [testingChannelId, setTestingChannelId] = useState<string | null>(null);
  const [channelTestResults, setChannelTestResults] = useState<
    Record<string, { tone: 'success' | 'danger'; text: string }>
  >({});
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [deletingChannelId, setDeletingChannelId] = useState<string | null>(null);

  const resetChannelEditor = (close = true) => {
    setEditingId('');
    setChannelName('');
    setChannelKind('feishu');
    setChannelEnabled(true);
    setEndpoint('');
    setFeishuAppId('');
    setFeishuReceiveId('');
    setFeishuReceiveIdType('open_id');
    setSmtpHost('');
    setSmtpPort('587');
    setSmtpUsername('');
    setSender('');
    setRecipients('');
    setSecret('');
    setChannelFieldErrors({});
    if (close) setEditorOpen(false);
  };

  const startEditChannel = (item: DeliveryChannelItem) => {
    setEditingId(item.id);
    setChannelName(item.name);
    setChannelKind(item.kind);
    setChannelEnabled(Boolean(item.enabled));
    setEndpoint('');
    setFeishuAppId('');
    setFeishuReceiveId('');
    setFeishuReceiveIdType('open_id');
    setSmtpHost('');
    setSmtpPort('587');
    setSmtpUsername('');
    setSender('');
    setRecipients('');
    setSecret('');
    setChannelFieldErrors({});
    setChannelFeedback(null);
    setEditorOpen(true);
  };

  const handleChannelSubmit = async (event: FormEvent) => {
    event.preventDefault();
    const submittedSecret = secret;
    setSecret('');
    setChannelFeedback(null);

    const errors: Record<string, string> = {};
    const trimmedName = channelName.trim();
    if (!trimmedName) errors.name = '请填写渠道名称';

    if (channelKind === 'smtp') {
      const host = smtpHost.trim();
      const port = Number(smtpPort);
      const senderEmail = sender.trim();
      const recipientList = recipients
        .split(',')
        .map((r) => r.trim())
        .filter(Boolean);
      if (!host || host.includes('/') || host.includes('@')) errors.smtp_host = '请填写有效的 SMTP 主机名';
      if (!Number.isInteger(port) || port < 1 || port > 65535) errors.smtp_port = '端口须为 1–65535 整数';
      if (smtpUsername.trim() && !validatePlainMailbox(smtpUsername)) errors.smtp_username = 'SMTP 用户名须为纯邮箱地址';
      if (!validatePlainMailbox(senderEmail)) errors.sender = '请填写有效的纯发件人邮箱';
      if (!recipientList.length || recipientList.length > 32 || recipientList.some((r) => !validatePlainMailbox(r))) {
        errors.recipients = '请填写 1–32 个逗号分隔的有效纯邮箱地址';
      }
      if (Object.keys(errors).length) {
        setChannelFieldErrors(errors);
        return;
      }
      const payload: DeliveryChannelSavePayload = {
        ...(editingId ? { id: editingId } : {}),
        name: trimmedName,
        kind: 'smtp',
        enabled: channelEnabled,
        smtp_host: host,
        smtp_port: port,
        smtp_username: smtpUsername.trim() || null,
        sender: senderEmail,
        recipients: recipientList,
        ...(submittedSecret ? { secret: submittedSecret } : {}),
      };
      setChannelFieldErrors({});
      const result = await onSaveDeliveryChannel?.(payload);
      if (result?.ok) {
        setChannelFeedback({ tone: 'success', text: editingId ? '通知渠道已更新。' : '通知渠道已创建并保存到本机凭据库。' });
        resetChannelEditor(true);
      } else {
        setChannelFeedback({ tone: 'danger', text: result?.error || '保存通知渠道失败，请核对参数。' });
      }
      return;
    }

    if (channelKind === 'feishu_app') {
      const trimmedAppId = feishuAppId.trim();
      const trimmedReceiveId = feishuReceiveId.trim();
      if (!trimmedAppId || /\s/.test(trimmedAppId)) errors.app_id = '请填写有效的飞书应用 App ID（如 cli_...）';
      if (!trimmedReceiveId || /\s/.test(trimmedReceiveId)) errors.receive_id = '请填写有效的接收者 ID（如个人 ou_...）';
      if (!editingId && !submittedSecret) errors.secret = '新建飞书自建应用渠道必须提供 App Secret';
      if (Object.keys(errors).length) {
        setChannelFieldErrors(errors);
        return;
      }
      const payload: DeliveryChannelSavePayload = {
        ...(editingId ? { id: editingId } : {}),
        name: trimmedName,
        kind: 'feishu_app',
        enabled: channelEnabled,
        app_id: trimmedAppId,
        receive_id: trimmedReceiveId,
        receive_id_type: feishuReceiveIdType,
        ...(submittedSecret ? { secret: submittedSecret } : {}),
      };
      setChannelFieldErrors({});
      const result = await onSaveDeliveryChannel?.(payload);
      if (result?.ok) {
        setChannelFeedback({ tone: 'success', text: editingId ? '通知渠道已更新。' : '通知渠道已创建并保存到本机凭据库。' });
        resetChannelEditor(true);
      } else {
        setChannelFeedback({ tone: 'danger', text: result?.error || '保存通知渠道失败，请核对参数。' });
      }
      return;
    }

    const endpointError = validateSafeEndpoint(endpoint);
    if (endpointError) errors.endpoint = endpointError;
    if (channelKind === 'webhook' && !editingId && !submittedSecret) {
      errors.secret = '新建签名 Webhook 必须提供签名密钥';
    }
    if (Object.keys(errors).length) {
      setChannelFieldErrors(errors);
      return;
    }
    const payload: DeliveryChannelSavePayload = {
      ...(editingId ? { id: editingId } : {}),
      name: trimmedName,
      kind: channelKind,
      enabled: channelEnabled,
      endpoint: endpoint.trim(),
      ...(submittedSecret ? { secret: submittedSecret } : {}),
    };
    setChannelFieldErrors({});
    const result = await onSaveDeliveryChannel?.(payload);
    if (result?.ok) {
      setChannelFeedback({ tone: 'success', text: editingId ? '通知渠道已更新。' : '通知渠道已创建并保存到本机凭据库。' });
      resetChannelEditor(true);
    } else {
      setChannelFeedback({ tone: 'danger', text: result?.error || '保存通知渠道失败，请核对参数。' });
    }
  };

  const handleTestChannel = async (item: DeliveryChannelItem) => {
    if (testingChannelId || deletingChannelId) return;
    setTestingChannelId(item.id);
    setChannelFeedback(null);
    const res = await onTestDeliveryChannel?.(item.id);
    setTestingChannelId(null);
    if (res?.ok) {
      const status = res.data?.status || 'sent';
      const latency = res.data?.latency_ms;
      const latencyText = typeof latency === 'number' ? ` · ${latency} ms` : '';
      setChannelTestResults((prev) => ({
        ...prev,
        [item.id]: { tone: 'success', text: `测试发送成功（${status}${latencyText}）` },
      }));
      return;
    }
    const errMsg =
      res?.status === 422 || res?.code === 'delivery_channel_unsafe_target'
        ? res?.error || '目标地址未通过安全校验（422），已拦截。'
        : res?.status === 429 || res?.code === 'delivery_channel_test_rate_limited'
          ? res?.error || '测试发送过于频繁（429），请稍后再试。'
          : res?.error || '测试发送失败。';
    setChannelTestResults((prev) => ({
      ...prev,
      [item.id]: { tone: 'danger', text: errMsg },
    }));
  };

  const handleConfirmDeleteChannel = async (item: DeliveryChannelItem) => {
    if (deletingChannelId || testingChannelId) return;
    setDeletingChannelId(item.id);
    setChannelFeedback(null);
    const res = await onDeleteDeliveryChannel?.(item.id);
    setDeletingChannelId(null);
    setConfirmDeleteId(null);
    if (res?.ok) {
      if (editingId === item.id) resetChannelEditor(true);
      setChannelTestResults((prev) => {
        const next = { ...prev };
        delete next[item.id];
        return next;
      });
      setChannelFeedback({ tone: 'success', text: `已删除通知渠道「${item.name}」。` });
      return;
    }
    const errMsg =
      res?.status === 409 || res?.code === 'delivery_channel_in_use'
        ? res?.error || '该渠道正被自动化任务引用，请先解除关联后再删除。'
        : res?.status === 404 || res?.code === 'delivery_channel_not_found'
          ? res?.error || '该渠道不存在或已被删除，已刷新列表。'
          : res?.error || '删除通知渠道失败。';
    setChannelFeedback({ tone: 'danger', text: errMsg });
  };

  const isAutomationDisabled = deliveryChannels.errorStatus === 404 || deliveryChannels.errorCode === 'automation_disabled';
  const isTenantBlocked = deliveryChannels.errorStatus === 403 || deliveryChannels.errorCode === 'server_capability_disabled';

  return (
    <div className="rwb-settings-stack">
      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <div className="rwb-sp-title-with-count">
            <h2 className="rwb-sp-group-title">外发通知渠道</h2>
            <span className="rwb-sp-group-count">{deliveryChannels.items.length}</span>
          </div>
          {!isAutomationDisabled && !isTenantBlocked ? (
            <button
              type="button"
              className="rwb-sp-btn is-primary"
              onClick={() => {
                if (editorOpen && !editingId) {
                  setEditorOpen(false);
                } else {
                  resetChannelEditor(false);
                  setEditorOpen(true);
                }
              }}
            >
              {editorOpen && !editingId ? (
                '收起表单'
              ) : (
                <>
                  <ShellIcon name="plus" />
                  <span>新建渠道</span>
                </>
              )}
            </button>
          ) : null}
        </div>

        <div className="rwb-sp-card">
          {isAutomationDisabled ? (
            <div className="rwb-sp-row">
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-title">外发通知未启用</span>
                <span className="rwb-sp-row-desc">当前服务关闭了自动化外发功能，暂不开放渠道配置。</span>
              </div>
            </div>
          ) : isTenantBlocked ? (
            <div className="rwb-sp-row">
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-title">当前账号无权修改渠道</span>
                <span className="rwb-sp-row-desc">多用户租户模式暂不允许独立修改外发渠道，请联系管理员。</span>
              </div>
            </div>
          ) : (
            <>
              {deliveryChannels.error ? (
                <div className="rwb-sp-substatus is-danger">
                  <span className="rwb-sp-dot is-danger" aria-hidden="true" />
                  <span>{deliveryChannels.error}</span>
                </div>
              ) : null}
              {channelFeedback ? (
                <div className={`rwb-sp-substatus ${channelFeedback.tone === 'success' ? 'is-live' : 'is-danger'}`}>
                  <span className={`rwb-sp-dot ${channelFeedback.tone === 'success' ? 'is-live' : 'is-danger'}`} aria-hidden="true" />
                  <span>{channelFeedback.text}</span>
                </div>
              ) : null}

              {deliveryChannels.items.length ? (
                <div role="list" aria-label="已配置通知渠道">
                  {deliveryChannels.items.map((item) => {
                    const meta = CHANNEL_KIND_META[item.kind] || CHANNEL_KIND_META.webhook;
                    const testResult = channelTestResults[item.id];
                    const isConfirmingDelete = confirmDeleteId === item.id;
                    const isTesting = testingChannelId === item.id;
                    const isDeleting = deletingChannelId === item.id;
                    return (
                      <div key={item.id} className="rwb-sp-ds-item" role="listitem">
                        <div className="rwb-sp-row">
                          <div className="rwb-sp-ds-left">
                            <span className={`rwb-sp-ds-avatar${meta.icon ? ' has-icon' : ` is-${meta.tone}`}`} aria-hidden="true">
                              {meta.icon ? (
                                <img src={meta.icon} alt="" className="rwb-sp-ds-avatar-img" loading="lazy" />
                              ) : (
                                <ShellIcon name={meta.svgIcon || 'send'} className="rwb-sp-ds-svg-icon" />
                              )}
                            </span>
                            <div className="rwb-sp-row-copy">
                              <span className="rwb-sp-row-title">{item.name}</span>
                              <span className="rwb-sp-row-desc">{meta.label} · 凭据已存本机凭据库</span>
                            </div>
                          </div>
                          <div className="rwb-sp-channel-actions">
                            <span className={`rwb-sp-status-pill ${item.enabled ? 'is-live' : ''}`}>
                              <span className={`rwb-sp-dot ${item.enabled ? 'is-live' : ''}`} aria-hidden="true" />
                              <span>{item.enabled ? '已启用' : '已停用'}</span>
                            </span>
                            <button
                              type="button"
                              className="rwb-sp-btn is-icon"
                              aria-label={isTesting ? '测试中…' : '测试连接'}
                              data-tooltip={isTesting ? '测试中…' : '测试连接'}
                              data-channel-test={item.id}
                              disabled={Boolean(testingChannelId) || isDeleting}
                              onClick={() => void handleTestChannel(item)}
                            >
                              <ShellIcon name={isTesting ? 'spinner' : 'share'} />
                            </button>
                            <button
                              type="button"
                              className="rwb-sp-btn is-icon"
                              aria-label="编辑"
                              data-tooltip="编辑"
                              data-channel-edit={item.id}
                              disabled={isTesting || isDeleting}
                              onClick={() => startEditChannel(item)}
                            >
                              <ShellIcon name="edit" />
                            </button>
                            {isConfirmingDelete ? (
                              <>
                                <button
                                  type="button"
                                  className="rwb-sp-btn is-danger-solid"
                                  data-channel-delete-confirm={item.id}
                                  disabled={isTesting || isDeleting}
                                  onClick={() => void handleConfirmDeleteChannel(item)}
                                >
                                  删除
                                </button>
                                <button
                                  type="button"
                                  className="rwb-sp-btn is-icon"
                                  aria-label="取消"
                                  data-tooltip="取消"
                                  data-channel-delete-cancel={item.id}
                                  disabled={isDeleting}
                                  onClick={() => setConfirmDeleteId(null)}
                                >
                                  <ShellIcon name="close" />
                                </button>
                              </>
                            ) : (
                              <button
                                type="button"
                                className="rwb-sp-btn is-icon is-danger"
                                aria-label="删除"
                                data-tooltip="删除"
                                data-channel-delete={item.id}
                                disabled={Boolean(deletingChannelId) || isTesting}
                                onClick={() => {
                                  setChannelFeedback(null);
                                  setConfirmDeleteId(item.id);
                                }}
                              >
                                <ShellIcon name="trash" />
                              </button>
                            )}
                          </div>
                        </div>
                        {testResult ? (
                          <div
                            className={`rwb-sp-substatus ${testResult.tone === 'success' ? 'is-live' : 'is-danger'}`}
                            data-channel-test-result={item.id}
                            data-tone={testResult.tone}
                            role={testResult.tone === 'danger' ? 'alert' : 'status'}
                          >
                            <span className={`rwb-sp-dot ${testResult.tone === 'success' ? 'is-live' : 'is-danger'}`} aria-hidden="true" />
                            <span>{testResult.text}</span>
                          </div>
                        ) : null}
                      </div>
                    );
                  })}
                </div>
              ) : (
                <div className="rwb-sp-chip-row">
                  <div className="rwb-sp-row-copy">
                    <span className="rwb-sp-row-title">暂未配置通知渠道</span>
                    <span className="rwb-sp-row-desc">选择一种渠道快速新建，用于推送研究简报与自动化告警。</span>
                  </div>
                  <div className="rwb-sp-channel-quick-bar">
                    {CHANNEL_KIND_OPTIONS.map(([kindId, kindLabel]) => {
                      const meta = CHANNEL_KIND_META[kindId] || CHANNEL_KIND_META.webhook;
                      return (
                        <button
                          key={kindId}
                          type="button"
                          className="rwb-sp-channel-quick-btn"
                          onClick={() => {
                            resetChannelEditor(false);
                            setChannelKind(kindId);
                            setEditorOpen(true);
                          }}
                        >
                          {meta.icon ? (
                            <img src={meta.icon} alt="" className="rwb-sp-channel-quick-icon" />
                          ) : (
                            <ShellIcon name={meta.svgIcon || 'send'} className="rwb-sp-channel-quick-icon" />
                          )}
                          <span>+ {kindLabel}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </div>

      {!isAutomationDisabled && !isTenantBlocked && (editorOpen || editingId) ? (
        <div className="rwb-sp-group">
          <div className="rwb-sp-group-header">
            <h2 className="rwb-sp-group-title">{editingId ? '编辑通知渠道' : '新建通知渠道'}</h2>
          </div>
          <form className="rwb-sp-card" data-settings-delivery-channel-form="" onSubmit={handleChannelSubmit}>
            <div className="rwb-sp-row">
              <div className="rwb-sp-row-copy">
                <label className="rwb-sp-row-title" htmlFor="dc-name">渠道名称</label>
                {channelFieldErrors.name ? (
                  <span className="rwb-sp-field-error">{channelFieldErrors.name}</span>
                ) : (
                  <span className="rwb-sp-row-desc">用于自动化任务中选择投递目标。</span>
                )}
              </div>
              <div className="rwb-sp-row-control">
                <input
                  id="dc-name"
                  name="name"
                  className="rwb-sp-secret-input"
                  value={channelName}
                  placeholder="例如：投研早报飞书群"
                  onChange={(e) => setChannelName(e.target.value)}
                />
              </div>
            </div>

            <div className="rwb-sp-row">
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-title">渠道类型</span>
                <span className="rwb-sp-row-desc">选择机器人、邮件或自定义 Webhook。</span>
              </div>
              <div className="rwb-sp-row-control">
                <SettingsSelect
                  id="dc-kind"
                  name="kind"
                  label="渠道类型"
                  value={channelKind}
                  options={CHANNEL_KIND_OPTIONS}
                  onChange={(val) => {
                    setChannelKind(val as DeliveryChannelItem['kind']);
                    setChannelFieldErrors({});
                  }}
                />
              </div>
            </div>

            {channelKind === 'smtp' ? (
              <>
                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <label className="rwb-sp-row-title" htmlFor="dc-smtp-host">SMTP 服务器与端口</label>
                    {channelFieldErrors.smtp_host || channelFieldErrors.smtp_port ? (
                      <span className="rwb-sp-field-error">{channelFieldErrors.smtp_host || channelFieldErrors.smtp_port}</span>
                    ) : (
                      <span className="rwb-sp-row-desc">例如 smtp.exmail.qq.com 与端口 587。</span>
                    )}
                  </div>
                  <div className="rwb-sp-row-control rwb-sp-inline-pair">
                    <input
                      id="dc-smtp-host"
                      name="smtp_host"
                      className="rwb-sp-compact-input"
                      value={smtpHost}
                      placeholder="smtp.example.com"
                      onChange={(e) => setSmtpHost(e.target.value)}
                    />
                    <input
                      name="smtp_port"
                      type="number"
                      className="rwb-sp-compact-input is-port"
                      value={smtpPort}
                      placeholder="587"
                      onChange={(e) => setSmtpPort(e.target.value)}
                    />
                  </div>
                </div>
                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <label className="rwb-sp-row-title" htmlFor="dc-sender">发件人与登录账号</label>
                    {channelFieldErrors.sender || channelFieldErrors.smtp_username ? (
                      <span className="rwb-sp-field-error">{channelFieldErrors.sender || channelFieldErrors.smtp_username}</span>
                    ) : (
                      <span className="rwb-sp-row-desc">登录账号可留空（默认同发件人）。</span>
                    )}
                  </div>
                  <div className="rwb-sp-row-control rwb-sp-inline-pair">
                    <input
                      id="dc-sender"
                      name="sender"
                      className="rwb-sp-compact-input"
                      value={sender}
                      placeholder="发件人邮箱"
                      onChange={(e) => setSender(e.target.value)}
                    />
                    <input
                      name="smtp_username"
                      className="rwb-sp-compact-input"
                      value={smtpUsername}
                      placeholder="SMTP 账号（可选）"
                      onChange={(e) => setSmtpUsername(e.target.value)}
                    />
                  </div>
                </div>
                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <label className="rwb-sp-row-title" htmlFor="dc-recipients">收件人列表</label>
                    {channelFieldErrors.recipients ? (
                      <span className="rwb-sp-field-error">{channelFieldErrors.recipients}</span>
                    ) : (
                      <span className="rwb-sp-row-desc">多个邮箱用英文逗号分隔，最多 32 个。</span>
                    )}
                  </div>
                  <div className="rwb-sp-row-control">
                    <input
                      id="dc-recipients"
                      name="recipients"
                      className="rwb-sp-secret-input"
                      value={recipients}
                      placeholder="a@example.com, b@example.com"
                      onChange={(e) => setRecipients(e.target.value)}
                    />
                  </div>
                </div>
              </>
            ) : channelKind === 'feishu_app' ? (
              <>
                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <label className="rwb-sp-row-title" htmlFor="dc-feishu-app-id">飞书应用 App ID</label>
                    {channelFieldErrors.app_id ? (
                      <span className="rwb-sp-field-error">{channelFieldErrors.app_id}</span>
                    ) : (
                      <span className="rwb-sp-row-desc">飞书开放平台自建应用的 App ID（以 cli_ 开头）。</span>
                    )}
                  </div>
                  <div className="rwb-sp-row-control">
                    <input
                      id="dc-feishu-app-id"
                      name="app_id"
                      className="rwb-sp-secret-input"
                      value={feishuAppId}
                      placeholder="cli_a1b2c3d4..."
                      onChange={(e) => setFeishuAppId(e.target.value)}
                    />
                  </div>
                </div>
                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <label className="rwb-sp-row-title" htmlFor="dc-feishu-receive-id">接收人 ID 与类型</label>
                    {channelFieldErrors.receive_id ? (
                      <span className="rwb-sp-field-error">{channelFieldErrors.receive_id}</span>
                    ) : (
                      <span className="rwb-sp-row-desc">个人单聊推荐使用 open_id（ou_ 开头），无需建群。</span>
                    )}
                  </div>
                  <div className="rwb-sp-row-control rwb-sp-inline-pair">
                    <input
                      id="dc-feishu-receive-id"
                      name="receive_id"
                      className="rwb-sp-compact-input"
                      value={feishuReceiveId}
                      placeholder="ou_..."
                      onChange={(e) => setFeishuReceiveId(e.target.value)}
                    />
                    <SettingsSelect
                      id="dc-feishu-receive-id-type"
                      name="receive_id_type"
                      label="接收者类型"
                      value={feishuReceiveIdType}
                      options={FEISHU_RECEIVE_ID_TYPE_OPTIONS}
                      onChange={(val) =>
                        setFeishuReceiveIdType(val as 'open_id' | 'user_id' | 'chat_id')
                      }
                    />
                  </div>
                </div>
              </>
            ) : (
              <div className="rwb-sp-row">
                <div className="rwb-sp-row-copy">
                  <label className="rwb-sp-row-title" htmlFor="dc-endpoint">Webhook 地址</label>
                  {channelFieldErrors.endpoint ? (
                    <span className="rwb-sp-field-error">{channelFieldErrors.endpoint}</span>
                  ) : (
                    <span className="rwb-sp-row-desc">支持 https:// 机器人地址或本机 127.0.0.1 调试地址。</span>
                  )}
                </div>
                <div className="rwb-sp-row-control">
                  <input
                    id="dc-endpoint"
                    name="endpoint"
                    className="rwb-sp-secret-input"
                    value={endpoint}
                    placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/..."
                    onChange={(e) => setEndpoint(e.target.value)}
                  />
                </div>
              </div>
            )}

            <div className="rwb-sp-row">
              <div className="rwb-sp-row-copy">
                <label className="rwb-sp-row-title" htmlFor="dc-secret">
                  {channelKind === 'smtp'
                    ? 'SMTP 密码 / 授权码'
                    : channelKind === 'feishu_app'
                      ? '飞书应用 App Secret'
                      : '签名密钥'}
                </label>
                {channelFieldErrors.secret ? (
                  <span className="rwb-sp-field-error">{channelFieldErrors.secret}</span>
                ) : (
                  <span className="rwb-sp-row-desc">
                    {editingId
                      ? '留空保留原密钥，仅存本机凭据库。'
                      : channelKind === 'webhook' || channelKind === 'feishu_app'
                        ? '必填，仅存本机凭据库。'
                        : '可选，仅存本机凭据库。'}
                  </span>
                )}
              </div>
              <div className="rwb-sp-row-control">
                <input
                  id="dc-secret"
                  name="secret"
                  type="password"
                  autoComplete="new-password"
                  className="rwb-sp-secret-input"
                  value={secret}
                  placeholder={editingId ? '••••••••（留空不修改）' : '输入密码或签名密钥'}
                  onChange={(e) => setSecret(e.target.value)}
                />
              </div>
            </div>

            <div className="rwb-sp-row">
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-title">启用此渠道</span>
                <span className="rwb-sp-row-desc">关闭后定时简报将跳过该渠道。</span>
              </div>
              <div className="rwb-sp-row-control">
                <ToggleSwitch
                  id="dc-enabled"
                  label="启用此渠道"
                  checked={channelEnabled}
                  onChange={(e) => setChannelEnabled(e.target.checked)}
                />
              </div>
            </div>

            <div className="rwb-sp-form-footer">
              <div className="rwb-sp-subactions-left">
                <button
                  type="button"
                  className="rwb-sp-btn is-icon"
                  aria-label="取消"
                  data-tooltip="取消"
                  onClick={() => resetChannelEditor(true)}
                >
                  <ShellIcon name="close" />
                </button>
                <button
                  type="submit"
                  className="rwb-sp-btn is-icon is-primary"
                  aria-label={deliveryChannels.saving ? '保存中…' : editingId ? '保存修改' : '创建渠道'}
                  data-tooltip={deliveryChannels.saving ? '保存中…' : editingId ? '保存修改' : '创建渠道'}
                  disabled={deliveryChannels.saving}
                >
                  <ShellIcon name={deliveryChannels.saving ? 'spinner' : 'save'} />
                </button>
              </div>
            </div>
          </form>
        </div>
      ) : null}
    </div>
  );
}

interface ChartPresetRecord {
  id: string;
  name: string;
  config: ChartPreferencesData;
}

const CHART_PRESETS_STORAGE_KEY = 'rwb-chart-presets-v1';

function readStoredChartPresets(): ChartPresetRecord[] {
  try {
    const raw = globalThis.localStorage?.getItem(CHART_PRESETS_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter((item) => item && typeof item.id === 'string' && typeof item.name === 'string' && item.config)
      .slice(0, 8)
      .map((item) => ({
        id: item.id,
        name: item.name.trim().slice(0, 20),
        config: normalizeChartPreferencesDraft(item.config),
      }))
      .filter((item) => item.name.length > 0);
  } catch {
    return [];
  }
}

function writeStoredChartPresets(presets: ChartPresetRecord[]): void {
  try {
    globalThis.localStorage?.setItem(CHART_PRESETS_STORAGE_KEY, JSON.stringify(presets.slice(0, 8)));
  } catch {
    // Ignore storage quota / privacy mode errors.
  }
}

function ChartPreferencesTab({
  chartPreferences,
  onSaveChartPreferences,
}: {
  chartPreferences: SettingsWorkbenchProps['chartPreferences'];
  onSaveChartPreferences?: SettingsWorkbenchProps['onSaveChartPreferences'];
}) {
  const [chartDraft, setChartDraft] = useState<ChartPreferencesData>(() =>
    normalizeChartPreferencesDraft(chartPreferences.data),
  );
  const [numericTextDrafts, setNumericTextDrafts] = useState<Record<string, string>>({});
  const [chartFeedback, setChartFeedback] = useState<{ tone: 'danger'; text: string } | null>(null);
  const [activeIndicatorId, setActiveIndicatorId] = useState<string>('macd');
  const [customPresets, setCustomPresets] = useState<ChartPresetRecord[]>(readStoredChartPresets);
  const [editingPresetId, setEditingPresetId] = useState<string | null>(null);
  const [addingPreset, setAddingPreset] = useState(false);
  const [presetNameDraft, setPresetNameDraft] = useState('');
  const saveTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (saveTimerRef.current !== null) window.clearTimeout(saveTimerRef.current);
    };
  }, []);

  useEffect(() => {
    if (chartPreferences.data) {
      setChartDraft(normalizeChartPreferencesDraft(chartPreferences.data));
      setNumericTextDrafts({});
    }
  }, [chartPreferences.data]);

  const commitChartPrefs = async (nextDraft: ChartPreferencesData) => {
    const error = validateChartDraft(nextDraft);
    if (error) {
      setChartFeedback({ tone: 'danger', text: error });
      return;
    }
    setChartFeedback(null);
    const result = await onSaveChartPreferences?.({
      panels: nextDraft.panels,
      favorites: nextDraft.favorites,
      indicator_settings: nextDraft.indicator_settings,
      chip_settings: nextDraft.chip_settings,
    });
    if (!result?.ok) {
      setChartFeedback({ tone: 'danger', text: result?.error || '保存图表偏好失败。' });
    }
  };

  const scheduleChartSave = (nextDraft: ChartPreferencesData, delayMs = 0) => {
    if (saveTimerRef.current !== null) {
      window.clearTimeout(saveTimerRef.current);
      saveTimerRef.current = null;
    }
    if (delayMs <= 0) {
      void commitChartPrefs(nextDraft);
      return;
    }
    saveTimerRef.current = window.setTimeout(() => {
      saveTimerRef.current = null;
      void commitChartPrefs(nextDraft);
    }, delayMs);
  };

  const updateChartDraft = (updater: (prev: ChartPreferencesData) => ChartPreferencesData, delayMs = 0) => {
    setChartDraft((prev) => {
      const next = updater(prev);
      scheduleChartSave(next, delayMs);
      return next;
    });
  };

  const toggleChartIndicator = (listKey: 'panels' | 'favorites', id: string) => {
    setChartFeedback(null);
    updateChartDraft((prev) => {
      const exists = prev[listKey].includes(id);
      const next = exists ? prev[listKey].filter((item) => item !== id) : [...prev[listKey], id];
      return { ...prev, [listKey]: next };
    }, 0);
  };

  const numericInputValue = (draftKey: string, current: number) =>
    Object.hasOwn(numericTextDrafts, draftKey) ? numericTextDrafts[draftKey] : String(current);

  const handleIndicatorInputChange = (id: string, key: string, raw: string) => {
    const draftKey = `ind:${id}.${key}`;
    setChartFeedback(null);
    setNumericTextDrafts((prev) => ({ ...prev, [draftKey]: raw }));
    if (raw.trim() === '') return;
    const parsed = Number(raw);
    if (!Number.isFinite(parsed)) return;
    updateChartDraft(
      (prev) => ({
        ...prev,
        indicator_settings: {
          ...prev.indicator_settings,
          [id]: { ...(prev.indicator_settings[id] || {}), [key]: parsed },
        },
      }),
      400,
    );
  };

  const handleChipNumericChange = (
    chipKey: 'decay' | 'overlayDays' | 'ageShort' | 'ageMiddle' | 'ageLong',
    raw: string,
  ) => {
    const draftKey = `chip:${chipKey}`;
    setChartFeedback(null);
    setNumericTextDrafts((prev) => ({ ...prev, [draftKey]: raw }));
    if (raw.trim() === '') return;
    const parsed = Number(raw);
    if (!Number.isFinite(parsed)) return;
    updateChartDraft(
      (prev) => ({
        ...prev,
        chip_settings: { ...prev.chip_settings, [chipKey]: parsed },
      }),
      400,
    );
  };

  const handleNumericInputBlur = (draftKey: string) => {
    setNumericTextDrafts((prev) => {
      if (!Object.hasOwn(prev, draftKey)) return prev;
      const raw = prev[draftKey];
      if (raw.trim() === '' || !Number.isFinite(Number(raw))) return prev;
      const next = { ...prev };
      delete next[draftKey];
      return next;
    });
  };

  const validateChartDraft = (draft: ChartPreferencesData): string => {
    const ind = draft.indicator_settings;
    for (const def of INDICATOR_DEFS) {
      for (const field of def.fields) {
        const val = ind[def.id]?.[field.key];
        if (!Number.isFinite(val) || val < field.min || val > field.max || (field.integer && !Number.isInteger(val))) {
          return `${def.name} · ${field.label} 参数须在 ${field.min}–${field.max} 之间${field.integer ? '（整数）' : ''}`;
        }
      }
    }
    if (ind.volume.short >= ind.volume.long) return '成交量短期周期必须小于长期周期';
    if (ind.wr.short >= ind.wr.long) return 'W&R 短期周期必须小于长期周期';
    if (ind.macd.fast >= ind.macd.slow) return 'MACD 快线周期必须小于慢线周期';
    if (!(ind.bias.short < ind.bias.middle && ind.bias.middle < ind.bias.long)) {
      return 'BIAS 周期必须满足 短 < 中 < 长';
    }
    if (!(ind.rsi.short < ind.rsi.middle && ind.rsi.middle < ind.rsi.long)) {
      return 'RSI 周期必须满足 短 < 中 < 长';
    }
    if (ind.sar.step > ind.sar.maximum) return 'SAR 步长不能超过极值';
    const c = draft.chip_settings;
    if (!Number.isFinite(c.ageShort) || !Number.isFinite(c.ageMiddle) || !Number.isFinite(c.ageLong) || !(c.ageShort < c.ageMiddle && c.ageMiddle < c.ageLong)) {
      return '筹码峰时间分段必须满足 短线 < 中线 < 长线';
    }
    if (!Number.isFinite(c.decay) || c.decay < 0 || c.decay > 10) return '筹码衰减系数必须在 0–10 之间';
    if (!Number.isFinite(c.overlayDays) || c.overlayDays < 1 || c.overlayDays > 10000 || !Number.isInteger(c.overlayDays)) {
      return '叠加天数必须为 1–10000 整数';
    }
    return '';
  };

  const handleSaveChartPrefs = async (event: FormEvent) => {
    event.preventDefault();
    const hasIncompleteNumeric = Object.values(numericTextDrafts).some(
      (val) => val.trim() === '' || !Number.isFinite(Number(val)),
    );
    if (hasIncompleteNumeric) {
      setChartFeedback({ tone: 'danger', text: '请填写完整的指标与筹码数值参数' });
      return;
    }
    await commitChartPrefs(chartDraft);
  };

  const defaultChartSnapshot = normalizeChartPreferencesDraft(null);
  const currentDraftKey = JSON.stringify(chartDraft);
  const isChartCustomized = currentDraftKey !== JSON.stringify(defaultChartSnapshot);
  const activePresetId = !isChartCustomized
    ? 'default'
    : customPresets.find((p) => JSON.stringify(p.config) === currentDraftKey)?.id || '';

  const saveCurrentAsPreset = () => {
    const trimmed = presetNameDraft.trim().slice(0, 20);
    if (!trimmed) return;
    const error = validateChartDraft(chartDraft);
    if (error) {
      setChartFeedback({ tone: 'danger', text: error });
      return;
    }
    const snapshot = normalizeChartPreferencesDraft(chartDraft);
    const existing = customPresets.find((p) => p.name === trimmed);
    const targetId = existing ? existing.id : `preset-${Date.now()}`;
    const nextPresets = existing
      ? customPresets.map((p) => (p.id === existing.id ? { ...p, config: snapshot } : p))
      : [...customPresets, { id: targetId, name: trimmed, config: snapshot }].slice(0, 8);
    setCustomPresets(nextPresets);
    writeStoredChartPresets(nextPresets);
    setEditingPresetId(targetId);
    setPresetNameDraft('');
    setAddingPreset(false);
    setChartFeedback(null);
  };

  const selectedCustomPreset =
    customPresets.find(
      (p) => p.id === (activePresetId && activePresetId !== 'default' ? activePresetId : editingPresetId),
    ) || null;
  const effectivePresetId = selectedCustomPreset ? selectedCustomPreset.id : 'default';
  const presetDirty = Boolean(selectedCustomPreset && activePresetId !== selectedCustomPreset.id);

  const updateSelectedPreset = () => {
    if (!selectedCustomPreset) return;
    const snapshot = normalizeChartPreferencesDraft(chartDraft);
    const nextPresets = customPresets.map((p) =>
      p.id === selectedCustomPreset.id ? { ...p, config: snapshot } : p,
    );
    setCustomPresets(nextPresets);
    writeStoredChartPresets(nextPresets);
    setChartFeedback(null);
  };

  const applyPresetConfig = (config: ChartPreferencesData, presetId: string | null = null) => {
    const normalized = normalizeChartPreferencesDraft(config);
    setEditingPresetId(presetId);
    setChartDraft(normalized);
    setNumericTextDrafts({});
    setChartFeedback(null);
    scheduleChartSave(normalized, 0);
  };

  const deleteCustomPreset = (presetId: string) => {
    const nextPresets = customPresets.filter((p) => p.id !== presetId);
    if (editingPresetId === presetId) setEditingPresetId(null);
    setCustomPresets(nextPresets);
    writeStoredChartPresets(nextPresets);
  };

  if (chartPreferences.loading && !chartPreferences.data) {
    return (
      <div className="rwb-settings-stack">
        <div className="rwb-sp-card">
          <div className="rwb-sp-row">
            <span className="rwb-sp-row-desc">正在读取图表默认偏好…</span>
          </div>
        </div>
      </div>
    );
  }

  return (
    <form className="rwb-settings-stack" data-chart-preferences-form="" onSubmit={handleSaveChartPrefs}>
      {chartPreferences.error ? (
        <div className="rwb-sp-card">
          <div className="rwb-sp-substatus is-danger">
            <span className="rwb-sp-dot is-danger" aria-hidden="true" />
            <span>{chartPreferences.error}</span>
          </div>
        </div>
      ) : null}

      {chartFeedback ? (
        <div className="rwb-sp-card">
          <div className="rwb-sp-substatus is-danger">
            <span className="rwb-sp-dot is-danger" aria-hidden="true" />
            <span>{chartFeedback.text}</span>
          </div>
        </div>
      ) : null}

      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <h2 className="rwb-sp-group-title">配置方案</h2>
          <button
            type="button"
            className="rwb-sp-reset-all-btn"
            disabled={chartPreferences.saving || !isChartCustomized}
            onClick={() => applyPresetConfig(defaultChartSnapshot)}
          >
            <ShellIcon name="undo" className="rwb-sp-inline-reset-icon" />
            <span>恢复默认图表偏好</span>
          </button>
        </div>
        <div className="rwb-sp-card">
          <div className="rwb-sp-preset-row">
            <div className="rwb-sp-preset-list" role="group" aria-label="图表配置方案">
              <div className={`rwb-sp-preset-pill${effectivePresetId === 'default' ? ' is-active' : ''}`}>
                <button
                  type="button"
                  className="rwb-sp-preset-select"
                  aria-pressed={effectivePresetId === 'default'}
                  onClick={() => applyPresetConfig(defaultChartSnapshot)}
                >
                  默认配置
                </button>
              </div>
              {customPresets.map((preset) => (
                <div
                  key={preset.id}
                  className={`rwb-sp-preset-pill${effectivePresetId === preset.id ? ' is-active' : ''}`}
                >
                  <button
                    type="button"
                    className="rwb-sp-preset-select"
                    aria-pressed={effectivePresetId === preset.id}
                    onClick={() => applyPresetConfig(preset.config, preset.id)}
                  >
                    {preset.name}
                  </button>
                  <button
                    type="button"
                    className="rwb-sp-preset-del"
                    aria-label={`删除方案 ${preset.name}`}
                    title="删除方案"
                    onClick={() => deleteCustomPreset(preset.id)}
                  >
                    <ShellIcon name="close" />
                  </button>
                </div>
              ))}
            </div>

            {addingPreset ? (
              <div className="rwb-sp-preset-create">
                <input
                  type="text"
                  className="rwb-sp-preset-input"
                  value={presetNameDraft}
                  placeholder="输入方案名称…"
                  maxLength={20}
                  autoFocus
                  onChange={(e) => setPresetNameDraft(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') {
                      e.preventDefault();
                      saveCurrentAsPreset();
                    } else if (e.key === 'Escape') {
                      setAddingPreset(false);
                      setPresetNameDraft('');
                    }
                  }}
                />
                <button
                  type="button"
                  className="rwb-sp-btn is-primary is-icon"
                  aria-label="保存"
                  data-tooltip="保存"
                  disabled={!presetNameDraft.trim()}
                  onClick={saveCurrentAsPreset}
                >
                  <ShellIcon name="save" />
                </button>
                <button
                  type="button"
                  className="rwb-sp-btn is-icon"
                  aria-label="取消"
                  data-tooltip="取消"
                  onClick={() => {
                    setAddingPreset(false);
                    setPresetNameDraft('');
                  }}
                >
                  <ShellIcon name="close" />
                </button>
              </div>
            ) : (
              <div className="rwb-sp-channel-actions">
                {presetDirty && selectedCustomPreset ? (
                  <button
                    type="button"
                    className="rwb-sp-btn is-primary"
                    onClick={updateSelectedPreset}
                  >
                    <ShellIcon name="save" />
                    <span>更新「{selectedCustomPreset.name}」</span>
                  </button>
                ) : null}
                {customPresets.length < 8 ? (
                  <button
                    type="button"
                    className="rwb-sp-btn is-primary"
                    onClick={() => setAddingPreset(true)}
                  >
                    <ShellIcon name="plus" />
                    <span>存为新方案</span>
                  </button>
                ) : null}
              </div>
            )}
          </div>
        </div>
      </div>

      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <h2 className="rwb-sp-group-title">技术指标</h2>
          <div className="rwb-sp-ind-legend" aria-hidden="true">
            <span className="rwb-sp-ind-legend-item">
              <ShellIcon name="check" className="rwb-sp-ind-check" />
              <span>默认展开副图</span>
            </span>
          </div>
        </div>
        <div className="rwb-sp-card">
          <div className="rwb-sp-chip-row">
            {(() => {
              const favoriteDefs = INDICATOR_DEFS.filter((def) => chartDraft.favorites.includes(def.id));
              const otherDefs = INDICATOR_DEFS.filter((def) => !chartDraft.favorites.includes(def.id));
              const renderChip = (def: (typeof INDICATOR_DEFS)[number], isFavorite: boolean) => {
                const active = activeIndicatorId === def.id;
                const inPanels = chartDraft.panels.includes(def.id);
                return (
                  <button
                    key={def.id}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    aria-label={inPanels ? `${def.name}（默认展开副图）` : def.name}
                    className={`rwb-sp-chip-toggle rwb-sp-ind-chip${isFavorite ? ' is-fav' : ' is-other'}${active ? ' is-checked' : ''}`}
                    onClick={() => setActiveIndicatorId(def.id)}
                  >
                    {inPanels ? <ShellIcon name="check" className="rwb-sp-ind-check" /> : null}
                    <span>{def.name}</span>
                  </button>
                );
              };
              return (
                <div className="rwb-sp-ind-groups" role="tablist" aria-label="选择要配置的技术指标">
                  {favoriteDefs.length > 0 ? (
                    <div className="rwb-sp-ind-group-row">
                      <span className="rwb-sp-ind-group-label">常用</span>
                      <div className="rwb-sp-chip-grid">
                        {favoriteDefs.map((def) => renderChip(def, true))}
                      </div>
                    </div>
                  ) : null}
                  {otherDefs.length > 0 ? (
                    <div className="rwb-sp-ind-group-row">
                      <span className="rwb-sp-ind-group-label">其他</span>
                      <div className="rwb-sp-chip-grid">
                        {otherDefs.map((def) => renderChip(def, false))}
                      </div>
                    </div>
                  ) : null}
                </div>
              );
            })()}
          </div>

          {(() => {
            const activeDef = INDICATOR_DEFS.find((d) => d.id === activeIndicatorId) || INDICATOR_DEFS[0];
            const inPanels = chartDraft.panels.includes(activeDef.id);
            const defaultInPanels = defaultChartSnapshot.panels.includes(activeDef.id);
            const inFavorites = chartDraft.favorites.includes(activeDef.id);
            const defaultInFavorites = defaultChartSnapshot.favorites.includes(activeDef.id);
            const activeModified = activeDef.fields.some(
              (f) => (chartDraft.indicator_settings[activeDef.id]?.[f.key] ?? f.def) !== f.def,
            );
            return (
              <div className="rwb-sp-ind-detail-panel">
                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <div className="rwb-sp-title-with-reset">
                      <span className="rwb-sp-row-title">{activeDef.name} · 默认展开副图</span>
                      <FieldResetButton
                        visible={inPanels !== defaultInPanels}
                        label={`${activeDef.name} 默认展开`}
                        onClick={() => toggleChartIndicator('panels', activeDef.id)}
                      />
                    </div>
                    <span className="rwb-sp-row-desc">打开个股或指数 K 线时自动展开此副图。</span>
                  </div>
                  <div className="rwb-sp-row-control">
                    <ToggleSwitch
                      id={`chart-panel-${activeDef.id}`}
                      data-chart-panel={activeDef.id}
                      label={`${activeDef.name} 默认展开副图`}
                      checked={inPanels}
                      onChange={() => toggleChartIndicator('panels', activeDef.id)}
                    />
                  </div>
                </div>

                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <div className="rwb-sp-title-with-reset">
                      <span className="rwb-sp-row-title">{activeDef.name} · 加入常用收藏</span>
                      <FieldResetButton
                        visible={inFavorites !== defaultInFavorites}
                        label={`${activeDef.name} 常用收藏`}
                        onClick={() => toggleChartIndicator('favorites', activeDef.id)}
                      />
                    </div>
                    <span className="rwb-sp-row-desc">固定显示在图表工具栏快捷切换区。</span>
                  </div>
                  <div className="rwb-sp-row-control">
                    <ToggleSwitch
                      id={`chart-fav-${activeDef.id}`}
                      data-chart-favorite={activeDef.id}
                      label={`${activeDef.name} 加入常用收藏`}
                      checked={inFavorites}
                      onChange={() => toggleChartIndicator('favorites', activeDef.id)}
                    />
                  </div>
                </div>

                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <div className="rwb-sp-title-with-reset">
                      <span className="rwb-sp-row-title">{activeDef.name} · 计算参数</span>
                      <FieldResetButton
                        visible={activeModified}
                        label={`${activeDef.name} 参数`}
                        onClick={() => {
                          const defaults = Object.fromEntries(activeDef.fields.map((f) => [f.key, f.def]));
                          setNumericTextDrafts((prev) => {
                            const next = { ...prev };
                            for (const f of activeDef.fields) delete next[`ind:${activeDef.id}.${f.key}`];
                            return next;
                          });
                          updateChartDraft(
                            (prev) => ({
                              ...prev,
                              indicator_settings: { ...prev.indicator_settings, [activeDef.id]: defaults },
                            }),
                            0,
                          );
                        }}
                      />
                    </div>
                    <span className="rwb-sp-row-desc">修改后自动保存，默认周期随时可一键还原。</span>
                  </div>
                  <div className="rwb-sp-row-control">
                    <div className="rwb-sp-indicator-fields">
                      {activeDef.fields.map((field) => {
                        const draftKey = `ind:${activeDef.id}.${field.key}`;
                        return (
                          <label key={field.key} className="rwb-sp-mini-num">
                            <span>{field.label}</span>
                            <input
                              type="number"
                              data-indicator-param={`${activeDef.id}.${field.key}`}
                              min={field.min}
                              max={field.max}
                              step={field.step}
                              value={numericInputValue(
                                draftKey,
                                chartDraft.indicator_settings[activeDef.id]?.[field.key] ?? field.def,
                              )}
                              onChange={(e) => handleIndicatorInputChange(activeDef.id, field.key, e.target.value)}
                              onBlur={() => handleNumericInputBlur(draftKey)}
                            />
                          </label>
                        );
                      })}
                    </div>
                  </div>
                </div>
              </div>
            );
          })()}
        </div>
      </div>

      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <h2 className="rwb-sp-group-title">筹码分布</h2>
        </div>
        <div className="rwb-sp-card">
          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <div className="rwb-sp-title-with-reset">
                <span className="rwb-sp-row-title">分布核算法</span>
                <FieldResetButton
                  visible={chartDraft.chip_settings.algorithm !== defaultChartSnapshot.chip_settings.algorithm}
                  label="分布核算法"
                  onClick={() =>
                    updateChartDraft(
                      (prev) => ({
                        ...prev,
                        chip_settings: { ...prev.chip_settings, algorithm: defaultChartSnapshot.chip_settings.algorithm },
                      }),
                      0,
                    )
                  }
                />
              </div>
              <span className="rwb-sp-row-desc">估算单日成交筹码的价格分布形态。</span>
            </div>
            <div className="rwb-sp-row-control">
              <div className="rwb-sp-seg-group" role="radiogroup" aria-label="分布核算法">
                {CHIP_ALGO_OPTIONS.map(([val, label]) => {
                  const active = chartDraft.chip_settings.algorithm === val;
                  return (
                    <button
                      key={val}
                      type="button"
                      role="radio"
                      aria-checked={active}
                      className={`rwb-sp-seg-btn${active ? ' is-active' : ''}`}
                      onClick={() =>
                        updateChartDraft(
                          (prev) => ({
                            ...prev,
                            chip_settings: { ...prev.chip_settings, algorithm: val },
                          }),
                          0,
                        )
                      }
                    >
                      {label}
                    </button>
                  );
                })}
              </div>
            </div>
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <div className="rwb-sp-title-with-reset">
                <span className="rwb-sp-row-title">默认在 K 线主图叠加筹码</span>
                <FieldResetButton
                  visible={chartDraft.chip_settings.overlayEnabled !== defaultChartSnapshot.chip_settings.overlayEnabled}
                  label="默认在 K 线主图叠加筹码"
                  onClick={() =>
                    updateChartDraft(
                      (prev) => ({
                        ...prev,
                        chip_settings: { ...prev.chip_settings, overlayEnabled: defaultChartSnapshot.chip_settings.overlayEnabled },
                      }),
                      0,
                    )
                  }
                />
              </div>
              <span className="rwb-sp-row-desc">打开行情图时自动开启筹码峰叠加层。</span>
            </div>
            <div className="rwb-sp-row-control">
              <ToggleSwitch
                id="chip-overlay-enabled"
                label="默认在 K 线主图叠加筹码"
                checked={chartDraft.chip_settings.overlayEnabled}
                onChange={(e) =>
                  updateChartDraft(
                    (prev) => ({
                      ...prev,
                      chip_settings: { ...prev.chip_settings, overlayEnabled: e.target.checked },
                    }),
                    0,
                  )
                }
              />
            </div>
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <div className="rwb-sp-title-with-reset">
                <span className="rwb-sp-row-title">显示筹码主峰价格线</span>
                <FieldResetButton
                  visible={chartDraft.chip_settings.showPeak !== defaultChartSnapshot.chip_settings.showPeak}
                  label="显示筹码主峰价格线"
                  onClick={() =>
                    updateChartDraft(
                      (prev) => ({
                        ...prev,
                        chip_settings: { ...prev.chip_settings, showPeak: defaultChartSnapshot.chip_settings.showPeak },
                      }),
                      0,
                    )
                  }
                />
              </div>
              <span className="rwb-sp-row-desc">在右侧筹码图高亮最密集持仓成本位。</span>
            </div>
            <div className="rwb-sp-row-control">
              <ToggleSwitch
                id="chip-show-peak"
                label="显示筹码主峰价格线"
                checked={chartDraft.chip_settings.showPeak}
                onChange={(e) =>
                  updateChartDraft(
                    (prev) => ({
                      ...prev,
                      chip_settings: { ...prev.chip_settings, showPeak: e.target.checked },
                    }),
                    0,
                  )
                }
              />
            </div>
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <div className="rwb-sp-title-with-reset">
                <span className="rwb-sp-row-title">衰减系数与回溯天数</span>
                <FieldResetButton
                  visible={
                    chartDraft.chip_settings.decay !== defaultChartSnapshot.chip_settings.decay ||
                    chartDraft.chip_settings.overlayDays !== defaultChartSnapshot.chip_settings.overlayDays
                  }
                  label="衰减系数与回溯天数"
                  onClick={() => {
                    setNumericTextDrafts((prev) => {
                      const next = { ...prev };
                      delete next['chip:decay'];
                      delete next['chip:overlayDays'];
                      return next;
                    });
                    updateChartDraft(
                      (prev) => ({
                        ...prev,
                        chip_settings: {
                          ...prev.chip_settings,
                          decay: defaultChartSnapshot.chip_settings.decay,
                          overlayDays: defaultChartSnapshot.chip_settings.overlayDays,
                        },
                      }),
                      0,
                    );
                  }}
                />
              </div>
              <span className="rwb-sp-row-desc">换手衰减（0–10）与主图叠加回溯天数。</span>
            </div>
            <div className="rwb-sp-row-control rwb-sp-inline-pair">
              <label className="rwb-sp-mini-num">
                <span>衰减</span>
                <input
                  name="chip_decay"
                  type="number"
                  min={0}
                  max={10}
                  step={0.1}
                  value={numericInputValue('chip:decay', chartDraft.chip_settings.decay)}
                  onChange={(e) => handleChipNumericChange('decay', e.target.value)}
                  onBlur={() => handleNumericInputBlur('chip:decay')}
                />
              </label>
              <label className="rwb-sp-mini-num">
                <span>回溯</span>
                <input
                  name="chip_overlay_days"
                  type="number"
                  min={1}
                  max={10000}
                  step={1}
                  value={numericInputValue('chip:overlayDays', chartDraft.chip_settings.overlayDays)}
                  onChange={(e) => handleChipNumericChange('overlayDays', e.target.value)}
                  onBlur={() => handleNumericInputBlur('chip:overlayDays')}
                />
              </label>
            </div>
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <div className="rwb-sp-title-with-reset">
                <span className="rwb-sp-row-title">筹码周期分段（天）</span>
                <FieldResetButton
                  visible={
                    chartDraft.chip_settings.ageShort !== defaultChartSnapshot.chip_settings.ageShort ||
                    chartDraft.chip_settings.ageMiddle !== defaultChartSnapshot.chip_settings.ageMiddle ||
                    chartDraft.chip_settings.ageLong !== defaultChartSnapshot.chip_settings.ageLong
                  }
                  label="筹码周期分段"
                  onClick={() => {
                    setNumericTextDrafts((prev) => {
                      const next = { ...prev };
                      delete next['chip:ageShort'];
                      delete next['chip:ageMiddle'];
                      delete next['chip:ageLong'];
                      return next;
                    });
                    updateChartDraft(
                      (prev) => ({
                        ...prev,
                        chip_settings: {
                          ...prev.chip_settings,
                          ageShort: defaultChartSnapshot.chip_settings.ageShort,
                          ageMiddle: defaultChartSnapshot.chip_settings.ageMiddle,
                          ageLong: defaultChartSnapshot.chip_settings.ageLong,
                        },
                      }),
                      0,
                    );
                  }}
                />
              </div>
              <span className="rwb-sp-row-desc">短线 &lt; 中线 &lt; 长线天数上限。</span>
            </div>
            <div className="rwb-sp-row-control rwb-sp-inline-pair">
              <label className="rwb-sp-mini-num">
                <span>短</span>
                <input
                  name="chip_age_short"
                  type="number"
                  min={1}
                  max={9998}
                  step={1}
                  value={numericInputValue('chip:ageShort', chartDraft.chip_settings.ageShort)}
                  onChange={(e) => handleChipNumericChange('ageShort', e.target.value)}
                  onBlur={() => handleNumericInputBlur('chip:ageShort')}
                />
              </label>
              <label className="rwb-sp-mini-num">
                <span>中</span>
                <input
                  name="chip_age_middle"
                  type="number"
                  min={2}
                  max={9999}
                  step={1}
                  value={numericInputValue('chip:ageMiddle', chartDraft.chip_settings.ageMiddle)}
                  onChange={(e) => handleChipNumericChange('ageMiddle', e.target.value)}
                  onBlur={() => handleNumericInputBlur('chip:ageMiddle')}
                />
              </label>
              <label className="rwb-sp-mini-num">
                <span>长</span>
                <input
                  name="chip_age_long"
                  type="number"
                  min={3}
                  max={10000}
                  step={1}
                  value={numericInputValue('chip:ageLong', chartDraft.chip_settings.ageLong)}
                  onChange={(e) => handleChipNumericChange('ageLong', e.target.value)}
                  onBlur={() => handleNumericInputBlur('chip:ageLong')}
                />
              </label>
            </div>
          </div>

          <div className="rwb-sp-chip-row">
            <div className="rwb-sp-title-with-reset">
              <span className="rwb-sp-row-title">显示筹码分段</span>
              <FieldResetButton
                visible={
                  JSON.stringify(chartDraft.chip_settings.visibleAges) !==
                  JSON.stringify(defaultChartSnapshot.chip_settings.visibleAges)
                }
                label="显示筹码分段"
                onClick={() =>
                  updateChartDraft(
                    (prev) => ({
                      ...prev,
                      chip_settings: {
                        ...prev.chip_settings,
                        visibleAges: [...defaultChartSnapshot.chip_settings.visibleAges],
                      },
                    }),
                    0,
                  )
                }
              />
            </div>
            <div className="rwb-sp-chip-grid">
              {CHIP_AGE_LABELS.map(([ageId, ageLabel]) => {
                const checked = chartDraft.chip_settings.visibleAges.includes(ageId);
                return (
                  <label key={ageId} className={`rwb-sp-chip-toggle${checked ? ' is-checked' : ''}`}>
                    <input
                      type="checkbox"
                      data-chip-age={ageId}
                      checked={checked}
                      onChange={() =>
                        updateChartDraft(
                          (prev) => {
                            const exists = prev.chip_settings.visibleAges.includes(ageId);
                            const nextAges = exists
                              ? prev.chip_settings.visibleAges.filter((a) => a !== ageId)
                              : [...prev.chip_settings.visibleAges, ageId];
                            return {
                              ...prev,
                              chip_settings: { ...prev.chip_settings, visibleAges: nextAges },
                            };
                          },
                          0,
                        )
                      }
                    />
                    <span>{ageLabel}</span>
                  </label>
                );
              })}
            </div>
          </div>
        </div>
      </div>
    </form>
  );
}

const DATA_TOKEN_FIELDS: Record<string, { field: string; label: string; placeholder?: string; mcpVerify?: boolean }> = {
  tinysoft: { field: 'token', label: '天软 CJ_KEY', placeholder: '输入天软 CJ_KEY…' },
  tushare: { field: 'token', label: 'Tushare Token', placeholder: '输入 Tushare Pro Token…' },
  tavily: { field: 'api_key', label: 'Tavily API Key', placeholder: '输入 Tavily API Key（tvly-...）' },
  bocha: { field: 'api_key', label: '博查 API Key', placeholder: '输入博查 Bocha API Key（sk-...）' },
  bing: { field: 'api_key', label: 'Bing API Key' },
  ext_ths: { field: 'refresh_token', label: 'Refresh Token', placeholder: '输入同花顺 refresh_token（仅存本机）' },
  ext_daole: { field: 'api_key', label: '道乐 API Key' },
  ext_tikhub: { field: 'api_key', label: 'TikHub API Key' },
  ext_cicc: { field: 'api_key', label: '中金点睛凭据 JSON' },
  ext_finance_mcp: { field: 'api_key', label: '华安 IFD MCP Key', mcpVerify: true },
  ext_gjresearch: { field: 'api_key', label: '国金金工 MCP Key', mcpVerify: true },
};

const WIND_ADAPTER_OPTIONS = [
  ['auto', '自动选择'],
  ['client_api', 'Wind Client API'],
  ['excel', 'Wind Excel 插件'],
] as const;

const MYSQL_TLS_OPTIONS = [
  ['required_no_verify', '强制 TLS（不校验证书）'],
] as const;

const MYSQL_CHARSET_OPTIONS = [
  ['gbk', 'gbk（华源金工库推荐）'],
  ['utf8mb4', 'utf8mb4'],
  ['utf8', 'utf8'],
] as const;

const DATA_AUTH_LABELS: Record<string, string> = {
  none: '内置公开',
  api_key: 'API Key',
  account: '账号凭据',
  terminal: '本机会话',
  local: '本机能力',
};

interface DataSourceRecord {
  id: string;
  name?: string;
  label?: string;
  group?: string;
  auth_type?: string;
  auth_kind?: string;
  description?: string;
  configured?: boolean;
  callable?: boolean;
  integration_completed?: boolean;
  bucket?: string;
  probe_status?: string;
  execution_mode?: string;
  storage?: string;
  error_code?: string;
  failure_code?: string;
  auto_probe_consent_required?: boolean;
  auto_probe_consent?: boolean;
  actions?: string[];
  stages?: Record<string, unknown>;
  execution_evidence?: Array<{ capability?: string; status?: string; completed_at?: string; failure_code?: string }>;
  readiness?: { failure_code?: string };
}

function dataSourceNeedsAuth(source: DataSourceRecord): boolean {
  const auth = source.auth_type || source.auth_kind || '';
  return auth === 'api_key' || auth === 'account' || auth === 'terminal';
}

function dataSourceAuthLabel(source: DataSourceRecord): string {
  return DATA_AUTH_LABELS[source.auth_type || source.auth_kind || ''] || '按来源要求';
}

type PublicSourceCategory = 'market' | 'macro' | 'news' | 'commodity';

const PUBLIC_SOURCE_CATEGORIES: ReadonlyArray<{ id: 'all' | PublicSourceCategory; label: string }> = [
  { id: 'all', label: '全部' },
  { id: 'market', label: '行情与基金' },
  { id: 'macro', label: '宏观与央行' },
  { id: 'news', label: '资讯与舆情' },
  { id: 'commodity', label: '大宗与商品' },
];

const PUBLIC_DUPLICATE_OR_META_IDS = new Set([
  'ext_registry',
  'cls',
  'eastmoney_fund',
  'eastmoney_market',
]);

const AUTH_SECONDARY_ALIAS_IDS = new Set(['zhiqiu_wechat', 'zhiqiu_transcript']);
const DEPRECATED_HIDDEN_SOURCE_IDS = new Set(['bing', 'ifind']);

const DATA_SOURCE_META: Record<
  string,
  {
    displayName?: string;
    badge: string;
    icon?: string;
    svgIcon?: string;
    padded?: boolean;
    tone?: string;
    category?: PublicSourceCategory;
    summary: string;
  }
> = {
  wind: { badge: 'W', icon: '/static/icons/sources/wind.png', tone: 'blue', summary: '万得金融终端 · 实时行情、财务、宏观与研报（本机会话）' },
  tinysoft: { badge: '天', icon: '/static/icons/sources/tinysoft.png', tone: 'teal', summary: '天软量化平台 · A股高频与因子数据（CJ_KEY）' },
  ifind: { badge: 'iF', icon: '/static/icons/sources/ext_ths.png', tone: 'indigo', summary: '同花顺 iFinD 桌面终端 · 行情与基本面数据（本机会话）' },
  mysql: {
    displayName: '华源金工 · 量化因子库（MySQL）',
    badge: '华源',
    icon: '/static/icons/sources/huayuan.png',
    padded: true,
    tone: 'amber',
    summary: '华源金工只读量化数仓 · 488 因子与 MFE、Barra CNE6、AI 打分、黄金择时与金工论文图谱（账号凭据）',
  },
  gsdatabase: {
    displayName: '国盛金工 · GSDatabase',
    badge: '国盛',
    icon: '/static/icons/sources/gsdatabase.png',
    padded: true,
    tone: 'indigo',
    summary: '国盛证券金工 OpenAPI · 115 高频 L2 因子簇、指增/ETF 轮动持仓权重、风格行业轮动与宏观配置（机构账号）',
  },
  ext_finance_mcp: {
    displayName: '华安基金 · 金融数据 MCP',
    badge: 'IFD',
    icon: '/static/icons/sources/ext_finance_mcp.png',
    tone: 'emerald',
    summary: '华安基金 IFD 金融 MCP · 盘面、公告与研报工具（API Key）',
  },
  ext_gjresearch: {
    displayName: '国金证券 · 金工 MCP',
    badge: 'GJ',
    icon: '/static/icons/sources/ext_gjresearch.png',
    tone: 'violet',
    summary: '国金证券金工研究 MCP · 量化指标与因子工具（API Key）',
  },
  ext_ths: { badge: '同', icon: '/static/icons/sources/ext_ths.png', tone: 'amber', summary: '同花顺官方 HTTP 接口 · 行情、财务与资讯（Refresh Token）' },
  ext_daole: { badge: '道', icon: '/static/icons/sources/ext_daole.png', tone: 'blue', summary: '道乐 / 乐数 · 基金与资管渠道数据接口（API Key）' },
  ext_tikhub: { badge: 'TH', icon: '/static/icons/sources/ext_tikhub.png', tone: 'violet', summary: 'TikHub · 社交媒体与舆情热度数据接口（API Key）' },
  ext_cicc: { badge: '中', icon: '/static/icons/sources/ext_cicc.png', tone: 'amber', summary: '中金点睛 · 中金研究报告与观点数据（API Key）' },
  tushare: { badge: 'TS', icon: '/static/icons/sources/tushare.png', padded: true, tone: 'blue', summary: 'Tushare Pro · A股日线、交易日历与财务指标（纯 HTTP Token）' },
  tavily: { badge: 'TV', icon: '/static/icons/sources/tavily.png', tone: 'teal', summary: '联网搜索 · Tavily 英文与全球实时网页/研报检索（API Key）' },
  bocha: {
    displayName: '博查搜索',
    badge: '博',
    icon: '/static/icons/sources/bocha.svg',
    padded: true,
    tone: 'blue',
    summary: '联网搜索 · 博查中文财经新闻与公开网页检索（API Key）',
  },
  bing: { badge: 'BG', icon: '/static/icons/sources/bing.svg', padded: true, tone: 'blue', summary: 'Bing Search · 已停服旧占位项（API Key）' },
  zhiqiu_reports: {
    displayName: '知丘',
    badge: '知',
    icon: '/static/icons/sources/zhiqiu.png',
    padded: true,
    tone: 'indigo',
    summary: '知丘 · 卖方研报（含原版 PDF）、公众号与业绩会/路演纪要（多账号池轮动）',
  },
  zhiqiu_wechat: { badge: '公', icon: '/static/icons/sources/zhiqiu.png', padded: true, tone: 'emerald', summary: '知丘公众号 · 投研公众号文章监控（账号凭据）' },
  zhiqiu_transcript: { badge: '纪', icon: '/static/icons/sources/zhiqiu.png', padded: true, tone: 'violet', summary: '知丘纪要 · 业绩会与路演调研纪要（账号凭据）' },
  // 行情与基金
  akshare: { badge: 'AK', icon: '/static/icons/sources/akshare.png', padded: true, category: 'market', summary: '开源 A 股、基金、期货与宏观免费数据接口' },
  baostock: { badge: 'BS', icon: '/static/icons/sources/baostock.png', padded: true, category: 'market', summary: '证券宝 · A 股历史日线与复权财务数据' },
  ext_eastmoney: { badge: '东', icon: '/static/icons/sources/ext_eastmoney.png', category: 'market', summary: 'A 股盘面、板块资金流与公募基金净值' },
  eastmoney_fund: { badge: '东', icon: '/static/icons/sources/ext_eastmoney.png', category: 'market', summary: '东方财富公募基金净值与持仓公开数据' },
  eastmoney_market: { badge: '东', icon: '/static/icons/sources/ext_eastmoney.png', category: 'market', summary: '东方财富 A 股与板块公开市场行情' },
  ext_tencent: { badge: '腾', icon: '/static/icons/sources/ext_tencent.png', padded: true, category: 'market', summary: 'A 股、港股与美股实时行情快照' },
  ext_sina: { badge: '浪', icon: '/static/icons/sources/ext_sina.png', padded: true, category: 'market', summary: '沪深港美行情、期货与财经快讯' },
  ext_yahoo: { badge: 'YF', icon: '/static/icons/sources/ext_yahoo.png', category: 'market', summary: '全球股票、ETF、指数与汇率历史行情' },
  yahoo: { badge: 'YF', icon: '/static/icons/sources/ext_yahoo.png', category: 'market', summary: '全球股票、ETF 与指数公开行情' },
  ext_nasdaq: { badge: 'NQ', icon: '/static/icons/sources/ext_nasdaq.png', padded: true, category: 'market', summary: '纳斯达克上市公司、财报日历与市场数据' },
  ext_cboe: { badge: 'CB', icon: '/static/icons/sources/ext_cboe.png', padded: true, category: 'market', summary: 'VIX 波动率指数与芝加哥期权交易所数据' },
  ext_csindex: { badge: '证', icon: '/static/icons/sources/ext_csindex.png', padded: true, category: 'market', summary: '中证系列指数成分股、权重与估值指标' },
  csindex: { badge: '证', icon: '/static/icons/sources/ext_csindex.png', padded: true, category: 'market', summary: '中证指数官方成分与估值公开数据' },
  ext_danjuan: { badge: '雪', icon: '/static/icons/sources/ext_danjuan.png', category: 'market', summary: '公募基金组合、指数估值百分位与净值' },
  ext_funddb: { badge: '韭', icon: '/static/icons/sources/ext_funddb.png', category: 'market', summary: '基金经理业绩、风格归因与指数估值' },
  ext_etfrun: { badge: 'ET', icon: '/static/icons/sources/ext_etfrun.png', padded: true, category: 'market', summary: '场内 ETF 份额变化、溢价率与资金流向' },
  ext_sw_crowding: { badge: '申', icon: '/static/icons/sources/ext_sw_crowding.png', category: 'market', summary: '申万一级 / 二级行业成交额占比与拥挤度' },
  ext_realfund: { displayName: 'realfund 基金估算', badge: 'RF', svgIcon: 'candles', tone: 'teal', category: 'market', summary: '公募基金盘中实时净值估算接口' },
  ext_moex: { badge: 'MX', svgIcon: 'company', tone: 'slate', category: 'market', summary: '俄罗斯股票、债券与商品公开市场数据' },
  global_indices: { badge: '全', svgIcon: 'globe', tone: 'blue', category: 'market', summary: '美欧亚主要股指与跨市场表现汇总' },
  // 宏观与央行
  ext_fred: { badge: 'FR', icon: '/static/icons/sources/ext_fred.png', padded: true, category: 'macro', summary: '美国利率、通胀、就业与全球宏观经济数据库' },
  ext_fed: { badge: '联', icon: '/static/icons/sources/ext_fed.png', padded: true, category: 'macro', summary: 'FOMC 利率决议、资产负债表与政策声明' },
  ext_nyfed: { badge: '纽', icon: '/static/icons/sources/ext_fed.png', padded: true, category: 'macro', summary: 'SOFR 利率、隔夜逆回购与全球供应链压力指数' },
  ext_atlantafed: { badge: '亚', icon: '/static/icons/sources/ext_atlantafed.png', padded: true, category: 'macro', summary: 'GDPNow 实时经济增速模型与薪资追踪' },
  ext_treasury: { badge: '财', icon: '/static/icons/sources/ext_treasury.png', padded: true, category: 'macro', summary: '美债收益率曲线、TGA 余额与国债拍卖数据' },
  ext_bls: { badge: 'BL', icon: '/static/icons/sources/ext_bls.png', padded: true, category: 'macro', summary: 'CPI 通胀、非农就业与失业率官方数据' },
  bea_archive: { badge: 'BE', icon: '/static/icons/sources/bea_archive.png', padded: true, category: 'macro', summary: '美国经济分析局 GDP、PCE 与国际收支档案' },
  ext_worldbank: { badge: 'WB', icon: '/static/icons/sources/ext_worldbank.png', padded: true, category: 'macro', summary: '全球各国宏观经济、人口与发展指标库' },
  ext_sec_edgar: { badge: 'SE', icon: '/static/icons/sources/ext_sec_edgar.png', padded: true, category: 'macro', summary: '美股 10-K / 10-Q 财报、13F 持仓与监管公告' },
  ext_ici_fund_flows: { badge: 'IC', svgIcon: 'layers', tone: 'blue', category: 'macro', summary: '美国投资公司协会周度 / 月度基金申赎资金流' },
  ext_trading_economics: { badge: 'TE', icon: '/static/icons/sources/ext_trading_economics.png', padded: true, category: 'macro', summary: '全球宏观数据发布日程与预期值对照' },
  ext_fed_text: { badge: '政', icon: '/static/icons/sources/ext_fed.png', padded: true, category: 'macro', summary: '美联储与欧央行官员讲话、会议纪要与政策原文' },
  ext_official_schedule: { badge: '日', svgIcon: 'calendarClock', tone: 'indigo', category: 'macro', summary: '国内外主要交易所休市与重要宏观发布日历' },
  // 资讯与舆情
  cnstock: { displayName: '中国证券网', badge: '上', svgIcon: 'newspaper', tone: 'blue', category: 'news', summary: '上海证券报新闻与快讯的本地归档，非实时' },
  ext_cls: { badge: '财', icon: '/static/icons/sources/ext_cls.png', category: 'news', summary: '7×24 小时 A 股电报快讯与盘面异动' },
  cls: { badge: '财', icon: '/static/icons/sources/ext_cls.png', category: 'news', summary: '7×24 小时 A 股电报快讯与盘面异动' },
  ext_wallstreetcn: { badge: '华', icon: '/static/icons/sources/ext_wallstreetcn.png', category: 'news', summary: '全球宏观、美股与跨市场实时快讯' },
  ext_jin10: { badge: '金', icon: '/static/icons/sources/ext_jin10.png', category: 'news', summary: '外汇、黄金与全球宏观数据即时播报' },
  ext_reuters_rss: { badge: 'RT', icon: '/static/icons/sources/ext_reuters_rss.png', padded: true, category: 'news', summary: '路透社全球财经、科技与地缘资讯订阅' },
  ext_google_news: { badge: 'GN', icon: '/static/icons/sources/ext_google_news.png', padded: true, category: 'news', summary: '按主题与标的聚合的全球公开新闻流' },
  ext_reddit: { badge: 'RD', icon: '/static/icons/sources/ext_reddit.png', category: 'news', summary: '海外投资与科技社区讨论热度追踪' },
  ext_polymarket: { badge: 'PM', icon: '/static/icons/sources/ext_polymarket.png', category: 'news', summary: '美联储降息、选举与重大事件隐含概率' },
  ext_forexfactory: { badge: 'FF', icon: '/static/icons/sources/ext_forexfactory.png', category: 'news', summary: '全球外汇与宏观高影响事件周历' },
  ext_coindesk: { badge: 'CD', icon: '/static/icons/sources/ext_coindesk.png', category: 'news', summary: '数字资产与区块链行业主流媒体资讯' },
  ext_cointelegraph: { badge: 'CT', icon: '/static/icons/sources/ext_cointelegraph.png', category: 'news', summary: '加密市场快讯与链上动态报道' },
  ext_aihot: { badge: 'AI', svgIcon: 'radar', tone: 'violet', category: 'news', summary: 'AI 领域热点事件与技术动态聚合' },
  ext_earnings_transcripts: { badge: '纪', svgIcon: 'document', tone: 'teal', category: 'news', summary: '公开渠道业绩说明会问答与管理层表态' },
  ext_tech_industry: { badge: '芯', svgIcon: 'network', tone: 'indigo', category: 'news', summary: '算力、晶圆代工与云厂商资本开支公开追踪' },
  ext_rss_feeds: { badge: 'RS', svgIcon: 'newspaper', tone: 'slate', category: 'news', summary: '白名单机构与行业媒体 RSS 聚合源' },
  // 大宗与商品
  ext_wgc: { badge: 'WG', icon: '/static/icons/sources/ext_wgc.png', padded: true, category: 'commodity', summary: '全球央行购金、黄金 ETF 持仓与供需报告' },
  ext_lbma: { badge: 'LB', icon: '/static/icons/sources/ext_lbma.png', padded: true, category: 'commodity', summary: '伦敦金银市场协会基准定价与金库库存' },
  ext_cftc: { badge: 'CF', icon: '/static/icons/sources/ext_cftc.png', padded: true, category: 'commodity', summary: '大宗商品与金融期货 COT 持仓周报' },
  ext_spdr: { badge: 'SP', icon: '/static/icons/sources/ext_spdr.png', padded: true, category: 'commodity', summary: 'GLD 全球最大黄金 ETF 每日持仓变动' },
  ext_kapsarc: { badge: 'KP', icon: '/static/icons/sources/ext_kapsarc.png', padded: true, category: 'commodity', summary: '能源、原油与关键矿产公开统计数据' },
  ext_datahub_gold: { displayName: 'DataHub 历史金价', badge: 'DH', icon: '/static/icons/sources/ext_datahub_gold.png', padded: true, category: 'commodity', summary: '长期历史黄金价格基准时间序列' },
  ext_golddata: { badge: 'GD', svgIcon: 'gauge', tone: 'amber', category: 'commodity', summary: '黄金宏观因子与多维比价公开数据' },
  ext_golddata_intel: { badge: '情', svgIcon: 'radar', tone: 'amber', category: 'commodity', summary: '贵金属市场异动与机构观点监测' },
  ext_global_commodity: { badge: '宗', svgIcon: 'layers', tone: 'amber', category: 'commodity', summary: '原油、有色与农产品官方供需平衡表' },
};

function dataSourceDisplayName(source: DataSourceRecord): string {
  return DATA_SOURCE_META[source.id]?.displayName || String(source.name || source.label || source.id || '未知来源');
}

function dataSourceVisualMeta(source: DataSourceRecord): {
  badge: string;
  icon?: string;
  svgIcon?: string;
  padded?: boolean;
  tone: string;
  category: PublicSourceCategory;
  summary: string;
} {
  const known = DATA_SOURCE_META[source.id];
  if (known) {
    return {
      badge: known.badge,
      icon: known.icon,
      svgIcon: known.svgIcon,
      padded: known.padded,
      tone: known.tone || 'slate',
      category: known.category || 'market',
      summary: known.summary,
    };
  }
  const name = dataSourceDisplayName(source);
  const badge = name.replace(/[^A-Za-z0-9\u4e00-\u9fa5]/g, '').slice(0, 2).toUpperCase() || 'DS';
  const auth = dataSourceAuthLabel(source);
  const summary = source.description ? `${source.description}（${auth}）` : `${auth}数据源`;
  return { badge, tone: 'slate', category: 'market', summary };
}

function dataSourceStatusMeta(source: DataSourceRecord): { label: string; tone: 'live' | 'configured' | 'warning' | 'danger' | 'muted' } {
  const evidence = Array.isArray(source.execution_evidence) ? source.execution_evidence : [];
  if (evidence.some((item) => item?.status === 'success')) return { label: '已验证', tone: 'live' };
  if (source.bucket === 'checking') return { label: '检测中', tone: 'configured' };
  if (source.bucket === 'system_fault') return { label: '连接异常', tone: 'danger' };
  if (source.bucket === 'not_delivered' || source.integration_completed === false) {
    return { label: '计划接入', tone: 'muted' };
  }
  if (!dataSourceNeedsAuth(source)) {
    if (
      source.probe_status === 'unavailable' ||
      source.error_code === 'local_data_bridge_offline'
    ) {
      return { label: '本机离线', tone: 'muted' };
    }
    if (source.execution_mode === 'local_bridge' && source.callable === false) {
      return { label: '未就绪', tone: 'warning' };
    }
    return { label: '可用', tone: 'live' };
  }
  if (source.bucket === 'available') return { label: '已连接', tone: 'live' };
  if (source.configured && source.callable) return { label: '已就绪', tone: 'live' };
  if (source.configured) return { label: '已配置', tone: 'configured' };
  return { label: '未配置', tone: 'muted' };
}

type ZhiqiuAccountDraft = {
  id: string;
  username: string;
  password: string;
  secret_configured: boolean;
};

function parseZhiqiuAccounts(configuration: Record<string, unknown> | null): ZhiqiuAccountDraft[] {
  const raw = Array.isArray(configuration?.accounts) ? configuration.accounts : [];
  const rows: ZhiqiuAccountDraft[] = raw
    .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === 'object'))
    .map((item, idx) => ({
      id: String(item.id || `account-${idx + 1}`),
      username: String(item.username || ''),
      password: '',
      secret_configured: Boolean(item.secret_configured),
    }));
  return rows.length
    ? rows
    : [{ id: 'account-1', username: '', password: '', secret_configured: false }];
}

function nextZhiqiuAccountId(rows: ZhiqiuAccountDraft[]): string {
  const used = new Set(rows.map((item) => item.id));
  for (let n = 1; n <= 99; n += 1) {
    const candidate = `account-${n}`;
    if (!used.has(candidate)) return candidate;
  }
  return `account-${Date.now()}`;
}

const EVIDENCE_CAPABILITY_LABELS: Record<string, string> = {
  market_bars: '行情 K 线',
  market_snapshot: '实时行情',
  market_intraday: '分时行情',
  index_data: '指数行情',
  financials: '财务数据',
  fund_data: '基金数据',
  search_news: '财经资讯',
  search_assets: '标的检索',
  trading_calendar: '交易日历',
  market_activity: '资金与两融',
  company_profile: '公司概况',
  risk_metrics: '风险指标',
  bond_data: '债券数据',
  factor_macro: '宏观与因子',
  external_data: '外部数据',
  table_query: '数据表查询',
  search_announcements: '公司公告',
  search_research: '卖方研报',
  search_web: '网页检索',
  database_schema: '库表结构',
  derivatives_data: '衍生品行情',
  industry_alt_data: '产业链与另类数据',
  quant_factor_data: '量化因子',
};

const EVIDENCE_STATUS_META: Record<string, { label: string; tone: string }> = {
  success: { label: '成功', tone: 'is-success' },
  partial: { label: '部分返回', tone: 'is-warning' },
  empty: { label: '空返回', tone: 'is-warning' },
  failed: { label: '失败', tone: 'is-danger' },
};

function formatEvidenceTime(iso?: string): string {
  if (!iso) return '';
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())} ${pad(dt.getHours())}:${pad(dt.getMinutes())}:${pad(dt.getSeconds())}`;
}

function DataSourceInlineEditor({
  source,
  configuration,
  busy,
  onSaveConnectionSilent,
  onRemoveConnection,
  bridgeMode = false,
  bridgeConnected = true,
  onBridgeSave,
  onBridgeProbe,
}: {
  source: DataSourceRecord;
  configuration: Record<string, unknown> | null;
  busy: boolean;
  onSaveConnectionSilent?: (sourceId: string, payload: Record<string, unknown>) => Promise<void> | void;
  onRemoveConnection?: (sourceId: string) => void;
  bridgeMode?: boolean;
  bridgeConnected?: boolean;
  onBridgeSave?: (sourceId: string, payload: Record<string, unknown>) => Promise<void> | void;
  onBridgeProbe?: (sourceId: string, mode: 'probe' | 'verify') => Promise<void> | void;
}) {
  const cfg = configuration || {};
  const isConfigLoading = configuration === null;
  const isZhiqiuSource = source.id === 'zhiqiu_reports' || AUTH_SECONDARY_ALIAS_IDS.has(source.id);
  const isGsDatabaseSource = source.id === 'gsdatabase';
  const [windAdapter, setWindAdapter] = useState(
    configuration ? String(configuration.preferred_adapter || 'auto') : '',
  );
  const [mysqlLabel, setMysqlLabel] = useState(String(cfg.label || '华源金工量化因子库'));
  const [mysqlHost, setMysqlHost] = useState(String(cfg.host || ''));
  const [mysqlPort, setMysqlPort] = useState(String(cfg.port || 3306));
  const [mysqlUser, setMysqlUser] = useState(String(cfg.user || ''));
  const [mysqlPassword, setMysqlPassword] = useState('');
  const [mysqlCharset, setMysqlCharset] = useState(String(cfg.charset || 'gbk'));
  const [mysqlTls, setMysqlTls] = useState(String(cfg.tls_mode || 'required_no_verify'));
  const [secretDraft, setSecretDraft] = useState('');
  const [mysqlDirty, setMysqlDirty] = useState(false);
  const [zhiqiuAccounts, setZhiqiuAccounts] = useState<ZhiqiuAccountDraft[]>(() =>
    parseZhiqiuAccounts(configuration),
  );
  const [zhiqiuDirty, setZhiqiuDirty] = useState(false);
  const firstGsAccount = parseZhiqiuAccounts(configuration)[0];
  const [gsAccountId, setGsAccountId] = useState(firstGsAccount?.id || 'default');
  const [gsUsername, setGsUsername] = useState(firstGsAccount?.username || '');
  const [gsPassword, setGsPassword] = useState('');
  const [gsSecretConfigured, setGsSecretConfigured] = useState(Boolean(firstGsAccount?.secret_configured));
  const [gsDirty, setGsDirty] = useState(false);
  const [confirmingRemove, setConfirmingRemove] = useState(false);
  const [bridgeInlineNotice, setBridgeInlineNotice] = useState('');

  useEffect(() => {
    if (configuration) {
      setWindAdapter(String(configuration.preferred_adapter || 'auto'));
      setMysqlLabel(String(configuration.label || '华源金工量化因子库'));
      setMysqlHost(String(configuration.host || ''));
      setMysqlPort(String(configuration.port || 3306));
      setMysqlUser(String(configuration.user || ''));
      setMysqlCharset(String(configuration.charset || 'gbk'));
      setMysqlTls(String(configuration.tls_mode || 'required_no_verify'));
    } else {
      setWindAdapter('');
    }
    const parsedAccounts = parseZhiqiuAccounts(configuration);
    setZhiqiuAccounts(parsedAccounts);
    setZhiqiuDirty(false);
    const gsFirst = parsedAccounts[0];
    setGsAccountId(gsFirst?.id || 'default');
    setGsUsername(gsFirst?.username || '');
    setGsPassword('');
    setGsSecretConfigured(Boolean(gsFirst?.secret_configured));
    setGsDirty(false);
    setSecretDraft('');
    setMysqlPassword('');
    setMysqlDirty(false);
    setConfirmingRemove(false);
    setBridgeInlineNotice('');
  }, [source.id, configuration]);

  const tokenMeta = DATA_TOKEN_FIELDS[source.id];
  const actions = Array.isArray(source.actions) ? source.actions : [];
  const isVerifyAuthSource = Boolean(tokenMeta?.mcpVerify || source.id === 'ext_ths');
  const canTestConnection = isVerifyAuthSource || actions.includes('probe') || dataSourceNeedsAuth(source);
  const canRemove = Boolean(
    source.configured && (Boolean(tokenMeta) || source.id === 'mysql' || isZhiqiuSource || isGsDatabaseSource),
  );
  const rawFailureCode = String(source.error_code || source.failure_code || source.readiness?.failure_code || '');
  const failureCode = rawFailureCode === 'auto_probe_consent_required' ? '' : rawFailureCode;
  const authCheck = (cfg.authorization_check || null) as { status?: string; message?: string; tool_count?: number } | null;
  const evidence = Array.isArray(source.execution_evidence) ? source.execution_evidence : [];
  const secretConfigured = Boolean(cfg.secret_configured || source.configured);

  const renderFormRows = () => {
    if (source.id === 'wind') {
      return (
        <div className="rwb-sp-row">
          <div className="rwb-sp-row-copy">
            <span className="rwb-sp-row-title">接入偏好</span>
            <span className="rwb-sp-row-desc">
              {bridgeMode
                ? '复用你本机已登录的 Wind 终端会话（需保持「本机连接」在线）。'
                : '复用本机已登录 Wind 会话，选择后自动保存。'}
            </span>
          </div>
          <div className="rwb-sp-row-control">
            {isConfigLoading && !windAdapter ? (
              <span className="rwb-sp-select-skeleton" aria-busy="true">
                读取中…
              </span>
            ) : (
              <SettingsSelect
                id="wind-adapter-select"
                name="preferred_adapter_ui"
                label="接入偏好"
                value={windAdapter || 'auto'}
                options={WIND_ADAPTER_OPTIONS}
                onChange={(nextValue) => {
                  if (bridgeMode && !bridgeConnected) {
                    setBridgeInlineNotice('请先点击顶部「连接我的电脑」完成本机连接（账号仅保存于你的电脑）。');
                    return;
                  }
                  setWindAdapter(nextValue);
                  if (bridgeMode && onBridgeSave) {
                    void onBridgeSave('wind', { preferred_adapter: nextValue });
                  } else {
                    void onSaveConnectionSilent?.('wind', { preferred_adapter: nextValue });
                  }
                }}
              />
            )}
          </div>
        </div>
      );
    }

    if (tokenMeta) {
      return (
        <div className="rwb-sp-row">
          <div className="rwb-sp-row-copy">
            <label className="rwb-sp-row-title" htmlFor={`conn-secret-${source.id}`}>
              {tokenMeta.label}
            </label>
            <span className="rwb-sp-row-desc">
              {bridgeMode
                ? secretConfigured
                  ? '已保存在本机私有目录，输入新密钥后点击保存覆盖。'
                  : '仅加密写入你的本机私有目录，服务器零留存。'
                : secretConfigured
                  ? '已保存在系统凭据库，输入新密钥后点击保存覆盖。'
                  : '仅写入本机凭据库，不进入聊天或日志。'}
            </span>
          </div>
          <div className="rwb-sp-row-control">
            <input
              id={`conn-secret-${source.id}`}
              type="password"
              name={tokenMeta.field}
              className="rwb-sp-secret-input"
              autoComplete="off"
              value={secretDraft}
              onChange={(event) => setSecretDraft(event.target.value)}
              placeholder={secretConfigured ? '••••••••（已保存）' : tokenMeta.placeholder || '粘贴密钥…'}
            />
          </div>
        </div>
      );
    }

    if (source.id === 'mysql') {
      return (
        <>
          <input type="hidden" name="charset" value={mysqlCharset} />
          <input type="hidden" name="tls_mode" value={mysqlTls} />
          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <label className="rwb-sp-row-title" htmlFor="mysql-label">连接名称</label>
              <span className="rwb-sp-row-desc">如「华源金工量化因子库」，仅用于本机识别。</span>
            </div>
            <div className="rwb-sp-row-control">
              <input
                id="mysql-label"
                name="label"
                className="rwb-sp-secret-input"
                value={mysqlLabel}
                placeholder="华源金工量化因子库"
                onChange={(event) => {
                  setMysqlLabel(event.target.value);
                  setMysqlDirty(true);
                }}
              />
            </div>
          </div>
          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <label className="rwb-sp-row-title" htmlFor="mysql-host">主机与端口</label>
              <span className="rwb-sp-row-desc">华源金工或自有只读量化 MySQL 实例地址（强制仅允许 SELECT 权限）。</span>
            </div>
            <div className="rwb-sp-row-control rwb-sp-inline-pair">
              <input
                id="mysql-host"
                name="host"
                className="rwb-sp-compact-input"
                value={mysqlHost}
                placeholder="例如 47.100.228.38"
                onChange={(event) => {
                  setMysqlHost(event.target.value);
                  setMysqlDirty(true);
                }}
              />
              <input
                name="port"
                type="number"
                className="rwb-sp-compact-input is-port"
                value={mysqlPort}
                placeholder="3306"
                onChange={(event) => {
                  setMysqlPort(event.target.value);
                  setMysqlDirty(true);
                }}
              />
            </div>
          </div>
          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <label className="rwb-sp-row-title" htmlFor="mysql-user">用户名与密码</label>
              <span className="rwb-sp-row-desc">密码仅存本机系统凭据库，留空保留现有密码。</span>
            </div>
            <div className="rwb-sp-row-control rwb-sp-inline-pair">
              <input
                id="mysql-user"
                name="user"
                className="rwb-sp-compact-input"
                value={mysqlUser}
                placeholder="只读用户名"
                onChange={(event) => {
                  setMysqlUser(event.target.value);
                  setMysqlDirty(true);
                }}
              />
              <input
                name="password"
                type="password"
                className="rwb-sp-compact-input"
                autoComplete="new-password"
                value={mysqlPassword}
                placeholder={secretConfigured ? '••••••••（已保存，留空保留）' : '密码'}
                onChange={(event) => {
                  setMysqlPassword(event.target.value);
                  setMysqlDirty(true);
                }}
              />
            </div>
          </div>
          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">字符集与 TLS</span>
              <span className="rwb-sp-row-desc">华源金工数仓需选 gbk；传输固定启用 TLS 加密。</span>
            </div>
            <div className="rwb-sp-row-control rwb-sp-inline-pair">
              <SettingsSelect
                id="mysql-charset-select"
                name="charset_ui"
                label="字符集"
                value={mysqlCharset}
                options={MYSQL_CHARSET_OPTIONS}
                onChange={(val) => {
                  setMysqlCharset(val);
                  setMysqlDirty(true);
                }}
              />
              <SettingsSelect
                id="mysql-tls-select"
                name="tls_mode_ui"
                label="TLS 加密"
                value={mysqlTls}
                options={MYSQL_TLS_OPTIONS}
                onChange={(val) => {
                  setMysqlTls(val);
                  setMysqlDirty(true);
                }}
              />
            </div>
          </div>
        </>
      );
    }

    if (isGsDatabaseSource) {
      return (
        <>
          <input type="hidden" name="accounts.0.id" value={gsAccountId || 'default'} />
          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <label className="rwb-sp-row-title" htmlFor="gsdatabase-user">国盛金工机构账号</label>
              <span className="rwb-sp-row-desc">
                登录 gsdatabase.net:21985 的机构用户名（若使用长期 API Token，用户名填 token）。
              </span>
            </div>
            <div className="rwb-sp-row-control">
              <input
                id="gsdatabase-user"
                name="accounts.0.username"
                className="rwb-sp-secret-input"
                autoComplete="off"
                value={gsUsername}
                placeholder="例如 hajj_xxx"
                onChange={(event) => {
                  setGsUsername(event.target.value);
                  setGsDirty(true);
                }}
              />
            </div>
          </div>
          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <label className="rwb-sp-row-title" htmlFor="gsdatabase-pass">登录密码 / API Token</label>
              <span className="rwb-sp-row-desc">
                {gsSecretConfigured
                  ? '已保存在本机系统凭据库，留空保留现有凭据；自动换取并缓存 Bearer Token。'
                  : '仅写入本机凭据库，不进入聊天或日志。'}
              </span>
            </div>
            <div className="rwb-sp-row-control">
              <input
                id="gsdatabase-pass"
                name="accounts.0.password"
                type="password"
                className="rwb-sp-secret-input"
                autoComplete="new-password"
                value={gsPassword}
                placeholder={gsSecretConfigured ? '••••••••（已保存，留空保留）' : '输入密码或 API Token…'}
                onChange={(event) => {
                  setGsPassword(event.target.value);
                  setGsDirty(true);
                }}
              />
            </div>
          </div>
        </>
      );
    }

    if (isZhiqiuSource) {
      return (
        <div className="rwb-sp-account-pool" data-zhiqiu-account-pool="">
          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">
                账号池（{zhiqiuAccounts.length} / 20）
              </span>
              <span className="rwb-sp-row-desc">
                支持多账号自动轮动防封与失败冷却切换；密码仅存本机系统凭据库，已保存账号留空即可保留原密码。
              </span>
            </div>
            <div className="rwb-sp-row-control">
              <button
                type="button"
                className="rwb-sp-btn"
                data-zhiqiu-add-account=""
                disabled={busy || zhiqiuAccounts.length >= 20}
                onClick={() => {
                  setZhiqiuAccounts((prev) => [
                    ...prev,
                    {
                      id: nextZhiqiuAccountId(prev),
                      username: '',
                      password: '',
                      secret_configured: false,
                    },
                  ]);
                  setZhiqiuDirty(true);
                }}
              >
                + 添加账号
              </button>
            </div>
          </div>
          {isConfigLoading ? (
            <div className="rwb-sp-row">
              <span className="rwb-sp-row-desc">正在读取本机已保存的账号池…</span>
            </div>
          ) : (
            <div className="rwb-sp-account-pool-list">
              {zhiqiuAccounts.map((acct, index) => (
                <div key={acct.id} className="rwb-sp-account-pool-row" data-zhiqiu-account-row={index}>
                  <input type="hidden" name={`accounts.${index}.id`} value={acct.id} />
                  <span className="rwb-sp-account-index" title={acct.secret_configured ? '已保存凭据' : '待保存'}>
                    <span
                      className={`rwb-sp-dot ${acct.secret_configured ? 'is-configured' : 'is-muted'}`}
                      aria-hidden="true"
                    />
                    <span>#{index + 1}</span>
                  </span>
                  <input
                    name={`accounts.${index}.username`}
                    className="rwb-sp-compact-input is-pool-field"
                    autoComplete="off"
                    value={acct.username}
                    placeholder="知丘账号（用户名 / 邮箱）"
                    aria-label={`知丘账号 ${index + 1}`}
                    onChange={(event) => {
                      const val = event.target.value;
                      setZhiqiuAccounts((prev) =>
                        prev.map((row, idx) => (idx === index ? { ...row, username: val } : row)),
                      );
                      setZhiqiuDirty(true);
                    }}
                  />
                  <input
                    type="password"
                    name={`accounts.${index}.password`}
                    className="rwb-sp-compact-input is-pool-field"
                    autoComplete="new-password"
                    value={acct.password}
                    placeholder={acct.secret_configured ? '••••••••（已保存，留空保留）' : '登录密码'}
                    aria-label={`知丘密码 ${index + 1}`}
                    onChange={(event) => {
                      const val = event.target.value;
                      setZhiqiuAccounts((prev) =>
                        prev.map((row, idx) => (idx === index ? { ...row, password: val } : row)),
                      );
                      setZhiqiuDirty(true);
                    }}
                  />
                  <button
                    type="button"
                    className="rwb-sp-account-remove"
                    data-zhiqiu-remove-account={index}
                    aria-label={`移除账号 ${index + 1}`}
                    title="移除该账号"
                    disabled={busy || zhiqiuAccounts.length <= 1}
                    onClick={() => {
                      setZhiqiuAccounts((prev) => prev.filter((_, idx) => idx !== index));
                      setZhiqiuDirty(true);
                    }}
                  >
                    ×
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      );
    }

    return null;
  };

  const zhiqiuValid =
    zhiqiuAccounts.length >= 1 &&
    zhiqiuAccounts.every(
      (acct) => acct.username.trim().length > 0 && (acct.secret_configured || acct.password.trim().length > 0),
    );
  const mysqlValid =
    mysqlLabel.trim().length > 0 &&
    mysqlHost.trim().length > 0 &&
    mysqlUser.trim().length > 0 &&
    (secretConfigured || mysqlPassword.trim().length > 0);
  const gsValid =
    gsUsername.trim().length > 0 && (gsSecretConfigured || gsPassword.trim().length > 0);
  const hasExplicitSaveForm =
    Boolean(tokenMeta) || source.id === 'mysql' || isZhiqiuSource || isGsDatabaseSource;
  const canSave = tokenMeta
    ? secretDraft.trim().length > 0
    : source.id === 'mysql'
      ? mysqlDirty && mysqlValid
      : isZhiqiuSource
        ? zhiqiuDirty && zhiqiuValid
        : isGsDatabaseSource
          ? gsDirty && gsValid
          : false;

  const buildBridgePayload = (): Record<string, unknown> | null => {
    if (tokenMeta) {
      const trimmed = secretDraft.trim();
      if (!trimmed) return null;
      return source.id === 'ext_ths'
        ? { api_key: trimmed, refresh_token: trimmed }
        : { [tokenMeta.field]: trimmed };
    }
    if (source.id === 'mysql') {
      const payload: Record<string, unknown> = {
        label: mysqlLabel.trim(),
        host: mysqlHost.trim(),
        port: Number.parseInt(mysqlPort, 10) || 3306,
        user: mysqlUser.trim(),
        charset: mysqlCharset,
        tls_mode: mysqlTls,
      };
      if (mysqlPassword.trim()) payload.password = mysqlPassword.trim();
      return payload;
    }
    if (isGsDatabaseSource) {
      const acc: Record<string, unknown> = {
        id: gsAccountId.trim() || 'default',
        username: gsUsername.trim(),
      };
      if (gsPassword.trim()) acc.password = gsPassword.trim();
      return { accounts: [acc] };
    }
    if (isZhiqiuSource) {
      return {
        accounts: zhiqiuAccounts.map((acct, index) => {
          const item: Record<string, unknown> = {
            id: acct.id.trim() || `account-${index + 1}`,
            username: acct.username.trim(),
          };
          if (acct.password.trim()) item.password = acct.password.trim();
          return item;
        }),
      };
    }
    return null;
  };

  return (
    <div className="rwb-sp-subpanel" id="connection-detail" data-connection-drawer="">
      <h2 id="connection-title" className="rwb-sr-only" tabIndex={-1}>
        {dataSourceDisplayName(source)}
      </h2>

      {bridgeMode ? (
        <div
          className={`rwb-sp-bridge-inline-note${!bridgeConnected ? ' is-warning' : ''}`}
          role={!bridgeConnected ? 'alert' : 'note'}
        >
          {!bridgeConnected
            ? '尚未连接你的电脑：请先点击顶部「连接我的电脑」完成安装（账号仅保存在你本机，不上传服务器）。'
            : '凭据仅加密下发并保存至你的本机私有目录（~/.rwb-bridge/connections/），服务器零留存。'}
        </div>
      ) : null}

      {bridgeInlineNotice ? (
        <div className="rwb-sp-bridge-inline-note is-warning" role="alert">
          {bridgeInlineNotice}
        </div>
      ) : null}

      {failureCode && failureCode !== 'local_data_bridge_offline' ? (
        <div className="rwb-sp-substatus is-danger" data-source-failure={failureCode}>
          <span className="rwb-sp-dot is-danger" aria-hidden="true" />
          <span>上次连接异常（{failureCode}），可点击「测试连接」重试。</span>
        </div>
      ) : null}

      {authCheck?.status === 'verified' || authCheck?.status === 'authenticated' ? (
        <div className="rwb-sp-substatus is-live" data-source-auth-status="verified">
          <span className="rwb-sp-dot is-live" aria-hidden="true" />
          <span>
            {authCheck.message || '连接验证通过'}
            {Number.isInteger(authCheck.tool_count) ? ` · ${authCheck.tool_count} 个工具` : ''}
          </span>
        </div>
      ) : authCheck?.status === 'failed' ? (
        <div className="rwb-sp-substatus is-danger" data-source-auth-status="failed">
          <span className="rwb-sp-dot is-danger" aria-hidden="true" />
          <span>{authCheck.message || '连接验证失败，请检查密钥或网络。'}</span>
        </div>
      ) : null}

      <form
        className="rwb-sp-subform"
        data-connection-config={!bridgeMode && hasExplicitSaveForm ? source.id : undefined}
        autoComplete="off"
        onSubmit={(event) => {
          if (bridgeMode) {
            event.preventDefault();
            if (!bridgeConnected) {
              setBridgeInlineNotice('请先点击顶部「连接我的电脑」完成本机连接（账号仅保存于你的电脑）。');
              return;
            }
            const payload = buildBridgePayload();
            if (payload && onBridgeSave) {
              setBridgeInlineNotice('');
              void onBridgeSave(source.id, payload);
            }
            return;
          }
          if (!hasExplicitSaveForm) event.preventDefault();
        }}
      >
        {renderFormRows()}

        <div className="rwb-sp-subactions">
          {canRemove && confirmingRemove ? (
            <div className="rwb-sp-remove-confirm">
              <span className="rwb-sp-row-desc">移除本机凭据？（历史快照保留）</span>
              <button
                type="button"
                className="rwb-sp-btn is-danger-solid"
                disabled={busy}
                onClick={() => {
                  if (bridgeMode && !bridgeConnected) {
                    setBridgeInlineNotice('请先点击顶部「连接我的电脑」完成本机连接（账号仅保存于你的电脑）。');
                    setConfirmingRemove(false);
                    return;
                  }
                  setConfirmingRemove(false);
                  onRemoveConnection?.(source.id);
                }}
              >
                移除
              </button>
              <button
                type="button"
                className="rwb-sp-btn is-icon"
                aria-label="取消"
                data-tooltip="取消"
                disabled={busy}
                onClick={() => setConfirmingRemove(false)}
              >
                <ShellIcon name="close" />
              </button>
            </div>
          ) : (
            <>
              {canRemove ? (
                <div className="rwb-sp-subactions-danger">
                  <button
                    type="button"
                    className="rwb-sp-btn is-icon is-danger"
                    aria-label="移除"
                    data-tooltip="移除"
                    data-connection-remove-trigger={source.id}
                    disabled={busy}
                    onClick={() => {
                      if (bridgeMode && !bridgeConnected) {
                        setBridgeInlineNotice('请先点击顶部「连接我的电脑」完成本机连接（账号仅保存于你的电脑）。');
                        return;
                      }
                      setConfirmingRemove(true);
                    }}
                  >
                    <ShellIcon name="trash" />
                  </button>
                </div>
              ) : null}
              <div className="rwb-sp-subactions-left">
                {canTestConnection ? (
                  <button
                    type="button"
                    className="rwb-sp-btn is-icon"
                    aria-label={busy ? '测试中…' : '测试连接'}
                    data-tooltip={busy ? '测试中…' : '测试连接'}
                    data-verify-source-auth={!bridgeMode && isVerifyAuthSource ? source.id : undefined}
                    data-connection-probe={!bridgeMode && !isVerifyAuthSource ? source.id : undefined}
                    disabled={busy}
                    onClick={
                      bridgeMode
                        ? () => {
                            if (!bridgeConnected) {
                              setBridgeInlineNotice('请先点击顶部「连接我的电脑」完成本机连接（账号仅保存于你的电脑）。');
                              return;
                            }
                            setBridgeInlineNotice('');
                            void onBridgeProbe?.(source.id, isVerifyAuthSource ? 'verify' : 'probe');
                          }
                        : undefined
                    }
                  >
                    <ShellIcon name={busy ? 'spinner' : 'share'} />
                  </button>
                ) : null}
                {hasExplicitSaveForm ? (
                  <button
                    type="submit"
                    className="rwb-sp-btn is-icon is-primary"
                    aria-label="保存"
                    data-tooltip={bridgeMode && !bridgeConnected ? '请先完成「本机连接」' : '保存'}
                    disabled={busy || !canSave}
                  >
                    <ShellIcon name="save" />
                  </button>
                ) : null}
              </div>
            </>
          )}
        </div>
      </form>

      {evidence.length ? (
        <details className="rwb-sp-subevidence">
          <summary>
            <span>最近取数记录（{evidence.length}）</span>
            <ShellIcon name="chevronDown" className="rwb-sp-subevidence-chevron" />
          </summary>
          <div className="rwb-sp-subevidence-body" data-execution-evidence="">
            <ul>
              {evidence.map((item, idx) => {
                const capKey = String(item.capability || '');
                const capLabel = EVIDENCE_CAPABILITY_LABELS[capKey] || capKey || '数据接口';
                const statusMeta = EVIDENCE_STATUS_META[String(item.status || '')] || {
                  label: item.status || '未知',
                  tone: '',
                };
                const timeText = formatEvidenceTime(item.completed_at);
                return (
                  <li key={`${capKey || idx}`} className="rwb-sp-subevidence-item">
                    <span className="rwb-sp-subevidence-main">
                      <span className="rwb-sp-subevidence-cap">{capLabel}</span>
                      <span className={`rwb-sp-subevidence-status ${statusMeta.tone}`}>
                        {statusMeta.label}
                      </span>
                    </span>
                    {timeText ? (
                      <time className="rwb-sp-subevidence-time" dateTime={item.completed_at}>
                        {timeText}
                      </time>
                    ) : null}
                  </li>
                );
              })}
            </ul>
          </div>
        </details>
      ) : null}
    </div>
  );
}

function DataSourcesSettingsTab({
  connections,
  selectedConnectionId,
  connectionDetailOpen,
  selectedConnectionConfiguration,
  busy,
  onSaveConnectionSilent,
  onRemoveConnection,
  topSlot,
  onRefreshAll,
  onSelectSource,
  bridgeMode = false,
  bridgeConnected = true,
  onBridgeSave,
  onBridgeProbe,
}: {
  connections: NonNullable<SettingsWorkbenchProps['connections']>;
  selectedConnectionId?: string;
  connectionDetailOpen?: boolean;
  selectedConnectionConfiguration?: Record<string, unknown> | null;
  busy: boolean;
  onSaveConnectionSilent?: (sourceId: string, payload: Record<string, unknown>) => Promise<void> | void;
  onRemoveConnection?: (sourceId: string) => void;
  topSlot?: ReactNode;
  onRefreshAll?: () => void;
  onSelectSource?: (sourceId: string) => void;
  bridgeMode?: boolean;
  bridgeConnected?: boolean;
  onBridgeSave?: (sourceId: string, payload: Record<string, unknown>) => Promise<void> | void;
  onBridgeProbe?: (sourceId: string, mode: 'probe' | 'verify') => Promise<void> | void;
}) {
  const [query, setQuery] = useState('');
  const [showPlanned, setShowPlanned] = useState(false);
  const [showPublic, setShowPublic] = useState(false);
  const [publicCategory, setPublicCategory] = useState<'all' | PublicSourceCategory>('all');
  const dsSearchInputRef = useRef<HTMLInputElement | null>(null);

  const rawSources = ((connections?.sources || []) as unknown as DataSourceRecord[]).filter((item) => item.group !== 'local');
  const hasPrimaryZhiqiu = rawSources.some((item) => item.id === 'zhiqiu_reports');
  const allSources = hasPrimaryZhiqiu
    ? rawSources.filter((item) => !AUTH_SECONDARY_ALIAS_IDS.has(item.id))
    : rawSources;
  const q = query.trim().toLocaleLowerCase();
  const matchesQuery = (source: DataSourceRecord) => {
    if (!q) return true;
    const visual = dataSourceVisualMeta(source);
    const hay = [dataSourceDisplayName(source), source.id, dataSourceAuthLabel(source), source.description, visual.summary]
      .filter(Boolean)
      .join(' ')
      .toLocaleLowerCase();
    return hay.includes(q);
  };

  const configured = allSources.filter((s) => dataSourceNeedsAuth(s) && s.configured === true && matchesQuery(s));
  const readyToConfigure = allSources.filter(
    (s) =>
      dataSourceNeedsAuth(s) &&
      !s.configured &&
      !DEPRECATED_HIDDEN_SOURCE_IDS.has(s.id) &&
      s.integration_completed !== false &&
      s.bucket !== 'not_delivered' &&
      matchesQuery(s),
  );
  const plannedAuth = allSources.filter(
    (s) =>
      dataSourceNeedsAuth(s) &&
      !s.configured &&
      !DEPRECATED_HIDDEN_SOURCE_IDS.has(s.id) &&
      (s.integration_completed === false || s.bucket === 'not_delivered') &&
      matchesQuery(s),
  );
  const publicSources = allSources.filter((s) => {
    if (dataSourceNeedsAuth(s)) return false;
    if (s.id === 'ext_registry') return false;
    if (!q) {
      if (PUBLIC_DUPLICATE_OR_META_IDS.has(s.id)) return false;
      if (s.integration_completed === false || s.bucket === 'not_delivered' || (s.error_code === 'blocked_dependency' && s.id !== 'cnstock')) {
        return false;
      }
    }
    return matchesQuery(s);
  });
  const publicCounts: Record<string, number> = { all: publicSources.length };
  for (const cat of PUBLIC_SOURCE_CATEGORIES) {
    if (cat.id !== 'all') {
      publicCounts[cat.id] = publicSources.filter((s) => dataSourceVisualMeta(s).category === cat.id).length;
    }
  }
  const effectivePublicCategory: 'all' | PublicSourceCategory =
    publicCategory !== 'all' && (publicCounts[publicCategory] || 0) === 0 ? 'all' : publicCategory;
  const filteredPublicSources =
    effectivePublicCategory === 'all'
      ? publicSources
      : publicSources.filter((s) => dataSourceVisualMeta(s).category === effectivePublicCategory);

  const renderSourceRow = (source: DataSourceRecord, options?: { planned?: boolean }) => {
    const selected =
      source.id === selectedConnectionId ||
      (source.id === 'zhiqiu_reports' && Boolean(selectedConnectionId && AUTH_SECONDARY_ALIAS_IDS.has(selectedConnectionId)));
    const expanded = Boolean(selected && connectionDetailOpen);
    const status = dataSourceStatusMeta(source);
    const visual = dataSourceVisualMeta(source);
    return (
      <div key={source.id} className={`rwb-sp-ds-item${expanded ? ' is-open' : ''}`}>
        <button
          type="button"
          className={`rwb-sp-row rwb-sp-ds-row${options?.planned ? ' is-subtle' : ''}`}
          data-connection-select={onSelectSource ? undefined : source.id}
          data-bridge-source-select={onSelectSource ? source.id : undefined}
          onClick={onSelectSource ? () => onSelectSource(source.id) : undefined}
          aria-pressed={selected}
          aria-expanded={expanded}
        >
          <div className="rwb-sp-ds-left">
            <span
              className={`rwb-sp-ds-avatar${visual.icon ? ` has-icon${visual.padded ? ' is-padded' : ''}` : ` is-${visual.tone}`}`}
              aria-hidden="true"
            >
              {visual.icon ? (
                <img
                  src={visual.icon}
                  alt=""
                  className={`rwb-sp-ds-avatar-img${visual.padded ? ' is-contain' : ''}`}
                  loading="lazy"
                />
              ) : visual.svgIcon ? (
                <ShellIcon name={visual.svgIcon} className="rwb-sp-ds-svg-icon" />
              ) : (
                visual.badge
              )}
            </span>
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">{dataSourceDisplayName(source)}</span>
              <span className="rwb-sp-row-desc">{visual.summary}</span>
            </div>
          </div>
          <div className="rwb-sp-ds-right">
            <span className={`rwb-sp-status-pill is-${status.tone}`}>
              <span className={`rwb-sp-dot is-${status.tone}`} aria-hidden="true" />
              <span>{status.label}</span>
            </span>
            <ShellIcon
              name="chevronDown"
              className={`rwb-sp-collapsible-chevron${expanded ? ' is-rotated' : ''}`}
            />
          </div>
        </button>
        {expanded ? (
          <DataSourceInlineEditor
            source={source}
            configuration={selectedConnectionConfiguration || null}
            busy={busy}
            onSaveConnectionSilent={onSaveConnectionSilent}
            onRemoveConnection={onRemoveConnection}
            bridgeMode={bridgeMode}
            bridgeConnected={bridgeConnected}
            onBridgeSave={onBridgeSave}
            onBridgeProbe={onBridgeProbe}
          />
        ) : null}
      </div>
    );
  };

  const renderPublicTile = (source: DataSourceRecord) => {
    const selected = source.id === selectedConnectionId;
    const expanded = Boolean(selected && connectionDetailOpen);
    const status = dataSourceStatusMeta(source);
    const visual = dataSourceVisualMeta(source);
    return (
      <div key={source.id} className={`rwb-sp-ds-public-cell${expanded ? ' is-open' : ''}`}>
        <button
          type="button"
          className="rwb-sp-ds-public-tile"
          data-connection-select={onSelectSource ? undefined : source.id}
          data-bridge-source-select={onSelectSource ? source.id : undefined}
          onClick={onSelectSource ? () => onSelectSource(source.id) : undefined}
          aria-pressed={selected}
          aria-expanded={expanded}
          title={`${dataSourceDisplayName(source)} — ${visual.summary}`}
        >
          <span
            className={`rwb-sp-ds-avatar${visual.icon ? ` has-icon${visual.padded ? ' is-padded' : ''}` : ` is-${visual.tone}`}`}
            aria-hidden="true"
          >
            {visual.icon ? (
              <img
                src={visual.icon}
                alt=""
                className={`rwb-sp-ds-avatar-img${visual.padded ? ' is-contain' : ''}`}
                loading="lazy"
              />
            ) : visual.svgIcon ? (
              <ShellIcon name={visual.svgIcon} className="rwb-sp-ds-svg-icon" />
            ) : (
              visual.badge
            )}
          </span>
          <div className="rwb-sp-ds-public-copy">
            <div className="rwb-sp-ds-public-head">
              <span className="rwb-sp-ds-public-name">{dataSourceDisplayName(source)}</span>
              <span className={`rwb-sp-dot is-${status.tone}`} title={status.label} aria-label={status.label} />
            </div>
            <span className="rwb-sp-ds-public-desc">{visual.summary}</span>
          </div>
        </button>
        {expanded ? (
          <DataSourceInlineEditor
            source={source}
            configuration={selectedConnectionConfiguration || null}
            busy={busy}
            onSaveConnectionSilent={onSaveConnectionSilent}
            onRemoveConnection={onRemoveConnection}
            bridgeMode={bridgeMode}
            bridgeConnected={bridgeConnected}
            onBridgeSave={onBridgeSave}
            onBridgeProbe={onBridgeProbe}
          />
        ) : null}
      </div>
    );
  };

  const publicIds = new Set(publicSources.map((s) => s.id));
  const plannedIds = new Set(plannedAuth.map((s) => s.id));

  useEffect(() => {
    if (q) {
      if (publicSources.length > 0) setShowPublic(true);
      if (plannedAuth.length > 0) setShowPlanned(true);
    }
  }, [q, publicSources.length, plannedAuth.length]);

  useEffect(() => {
    if (!connectionDetailOpen || !selectedConnectionId) return;
    if (publicIds.has(selectedConnectionId)) setShowPublic(true);
    if (plannedIds.has(selectedConnectionId)) setShowPlanned(true);
  }, [selectedConnectionId, connectionDetailOpen]);

  const publicExpanded = showPublic;
  const plannedExpanded = showPlanned;

  const totalMatches = configured.length + readyToConfigure.length + publicSources.length + plannedAuth.length;

  return (
    <div className="rwb-settings-stack" data-connection-scope="data" data-selected-connection={selectedConnectionId || ''}>
      {topSlot}
      <div className="rwb-sp-ds-toolbar">
        <div className="rwb-sp-ds-search">
          <ShellIcon name="search" className="rwb-sp-ds-search-icon" />
          <input
            ref={dsSearchInputRef}
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="搜索数据源名称、接口或类型…"
            aria-label="搜索数据源"
          />
          {q !== '' ? (
            <button
              type="button"
              className="rwb-sp-ds-search-clear"
              aria-label="清空数据源搜索"
              onClick={() => {
                setQuery('');
                dsSearchInputRef.current?.focus();
              }}
            >
              ×
            </button>
          ) : null}
        </div>
        <RefreshButton
          size="sm"
          label="重新检测全部"
          loadingLabel="检测中…"
          loading={Boolean(busy)}
          disabled={busy}
          data-refresh={onRefreshAll ? undefined : ''}
          onClick={onRefreshAll}
        />
      </div>

      {q !== '' && totalMatches === 0 ? (
        <div className="rwb-sp-ds-empty" data-ds-empty-state="" role="status">
          <p className="rwb-sp-ds-empty-title">未找到匹配「{q}」的数据源</p>
          <p className="rwb-sp-ds-empty-desc">可更换关键词或清空搜索条件查看全部数据源。</p>
          <button
            type="button"
            className="rwb-sp-btn"
            onClick={() => {
              setQuery('');
              dsSearchInputRef.current?.focus();
            }}
          >
            清空搜索
          </button>
        </div>
      ) : (
        <>
          {!q || configured.length > 0 ? (
            <div className="rwb-sp-group">
              <div className="rwb-sp-group-header">
                <div className="rwb-sp-title-with-count">
                  <h2 className="rwb-sp-group-title">已配置</h2>
                  <span className="rwb-sp-group-count">{configured.length}</span>
                </div>
              </div>
              <div className="rwb-sp-card">
                {configured.length ? (
                  configured.map((source) => renderSourceRow(source))
                ) : (
                  <div className="rwb-sp-row">
                    <span className="rwb-sp-row-desc">暂无已配置的凭据数据源，可从下方选择添加。</span>
                  </div>
                )}
              </div>
            </div>
          ) : null}

          {readyToConfigure.length || plannedAuth.length ? (
            <div className="rwb-sp-group">
              <div className="rwb-sp-group-header">
                <div className="rwb-sp-title-with-count">
                  <h2 className="rwb-sp-group-title">可配置的数据源</h2>
                  <span className="rwb-sp-group-count">
                    {readyToConfigure.length + (plannedExpanded ? plannedAuth.length : 0)}
                  </span>
                </div>
                {plannedAuth.length > 0 ? (
                  <button
                    type="button"
                    className="rwb-sp-ds-group-toggle"
                    data-toggle-planned-sources=""
                    aria-expanded={plannedExpanded}
                    onClick={() => setShowPlanned((prev) => !prev)}
                  >
                    <span>
                      {plannedExpanded
                        ? '收起规划中数据源'
                        : `查看规划中数据源 (${plannedAuth.length})`}
                    </span>
                    <ShellIcon
                      name="chevronDown"
                      className={`rwb-sp-collapsible-chevron${plannedExpanded ? ' is-rotated' : ''}`}
                    />
                  </button>
                ) : null}
              </div>
              {readyToConfigure.length || (plannedExpanded && plannedAuth.length) ? (
                <div className="rwb-sp-card">
                  {readyToConfigure.map((source) => renderSourceRow(source))}
                  {plannedExpanded && plannedAuth.length
                    ? plannedAuth.map((source) => renderSourceRow(source, { planned: true }))
                    : null}
                </div>
              ) : null}
            </div>
          ) : null}

          {publicSources.length ? (
            <div className="rwb-sp-group">
              <div className="rwb-sp-group-header">
                <div className="rwb-sp-title-with-count">
                  <h2 className="rwb-sp-group-title">内置公开来源</h2>
                  <span className="rwb-sp-group-count">{publicSources.length}</span>
                </div>
              </div>
              <div className="rwb-sp-card">
                <div className="rwb-sp-ds-filter-bar" role="tablist" aria-label="公开数据源分类">
                  {PUBLIC_SOURCE_CATEGORIES.map((cat) => {
                    const count = publicCounts[cat.id] || 0;
                    if (cat.id !== 'all' && count === 0) return null;
                    const active = effectivePublicCategory === cat.id;
                    return (
                      <button
                        key={cat.id}
                        type="button"
                        role="tab"
                        aria-selected={active}
                        className={`rwb-sp-ds-filter-pill${active ? ' is-active' : ''}`}
                        onClick={() => setPublicCategory(cat.id)}
                      >
                        <span>{cat.label}</span>
                        <span className="rwb-sp-ds-filter-count">{count}</span>
                      </button>
                    );
                  })}
                </div>
                <div className="rwb-sp-ds-public-grid-scroll">
                  <div className="rwb-sp-ds-public-grid">{filteredPublicSources.map(renderPublicTile)}</div>
                </div>
              </div>
            </div>
          ) : null}
        </>
      )}
    </div>
  );
}

function UnifiedBridgeDataSourcesView({
  mcpEnabled,
}: {
  mcpEnabled: boolean;
}) {
  const [catalog, setCatalog] = useState<
    (NonNullable<SettingsWorkbenchProps['connections']> & {
      bridge?: BridgeStatusData | null;
      active_client_id?: string | null;
      upgrade_required?: boolean;
    }) | null
  >(null);
  const [loading, setLoading] = useState(false);
  const [mutating, setMutating] = useState(false);
  const [errorMessage, setErrorMessage] = useState('');
  const [selectedSourceId, setSelectedSourceId] = useState('');
  const [detailOpen, setDetailOpen] = useState(false);
  const [selectedConfig, setSelectedConfig] = useState<Record<string, unknown> | null>(null);
  const [selectedTarget, setSelectedTarget] = useState<string>('__auto__');
  const [setupOpen, setSetupOpen] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const reqGenRef = useRef(0);
  const configAbortRef = useRef<AbortController | null>(null);
  const configGenRef = useRef(0);

  const notify = (msg: string, tone: 'success' | 'info' | 'warning' | 'error' = 'info') => {
    const fn =
      typeof window !== 'undefined'
        ? (window as unknown as { __rwbToast?: (m: string, t?: string) => void }).__rwbToast
        : undefined;
    if (typeof fn === 'function') fn(msg, tone);
  };

  const loadSources = useCallback(async (targetOverride?: string) => {
    if (typeof fetch !== 'function') return;
    abortRef.current?.abort();
    const ctrl = typeof AbortController === 'function' ? new AbortController() : null;
    abortRef.current = ctrl;
    const gen = ++reqGenRef.current;
    setLoading(true);
    setErrorMessage('');
    const effectiveTarget = targetOverride ?? selectedTarget;
    const qs =
      effectiveTarget && effectiveTarget !== '__auto__' && effectiveTarget !== '__all__'
        ? `?client_id=${encodeURIComponent(effectiveTarget)}`
        : '';
    try {
      const res = await fetch(withBase(`/api/server/data-bridge/sources${qs}`), {
        credentials: 'same-origin',
        cache: 'no-store',
        ...(ctrl ? { signal: ctrl.signal } : {}),
      });
      if (gen !== reqGenRef.current || ctrl?.signal.aborted) return;
      if (!res.ok) {
        setErrorMessage('读取数据源目录失败，请稍后重试。');
        return;
      }
      const data = (await res.json()) as NonNullable<typeof catalog>;
      if (gen !== reqGenRef.current || ctrl?.signal.aborted) return;
      setCatalog(data);
    } catch (err) {
      if (gen !== reqGenRef.current || ctrl?.signal.aborted || (err instanceof Error && err.name === 'AbortError')) {
        return;
      }
      setErrorMessage('读取数据源目录失败，请检查网络连接。');
    } finally {
      if (gen === reqGenRef.current) setLoading(false);
    }
  }, [selectedTarget]);

  useEffect(() => {
    void loadSources();
    return () => {
      abortRef.current?.abort();
      reqGenRef.current += 1;
    };
  }, [loadSources]);

  const bridge = catalog?.bridge || null;
  const devices = resolveBridgeDevices(bridge);
  const bridgeConnected = Boolean(bridge?.connected) && devices.length > 0;
  const selectedDeviceStillOnline =
    selectedTarget === '__auto__' ||
    selectedTarget === '__all__' ||
    devices.some((device) => device.client_id === selectedTarget);
  const effectiveSelectedTarget = selectedDeviceStillOnline ? selectedTarget : '__auto__';
  const targetClientId =
    effectiveSelectedTarget !== '__auto__' && effectiveSelectedTarget !== '__all__'
      ? effectiveSelectedTarget
      : devices[0]?.client_id || null;
  const broadcastAll = effectiveSelectedTarget === '__all__' && devices.length > 1;

  useEffect(() => {
    if (!selectedDeviceStillOnline) {
      setSelectedTarget('__auto__');
    }
  }, [selectedDeviceStillOnline]);

  const loadSourceConfig = useCallback(
    async (sourceId: string) => {
      if (!sourceId || typeof fetch !== 'function') return;
      configAbortRef.current?.abort();
      const ctrl = typeof AbortController === 'function' ? new AbortController() : null;
      configAbortRef.current = ctrl;
      const gen = ++configGenRef.current;
      setSelectedConfig(null);
      const qs = targetClientId ? `?client_id=${encodeURIComponent(targetClientId)}` : '';
      try {
        const res = await fetch(
          withBase(`/api/server/data-bridge/sources/${encodeURIComponent(sourceId)}/configuration${qs}`),
          {
            credentials: 'same-origin',
            cache: 'no-store',
            ...(ctrl ? { signal: ctrl.signal } : {}),
          },
        );
        if (gen !== configGenRef.current || ctrl?.signal.aborted) return;
        if (res.ok) {
          const data = (await res.json()) as Record<string, unknown>;
          if (gen !== configGenRef.current || ctrl?.signal.aborted) return;
          setSelectedConfig(data);
        } else {
          setSelectedConfig({});
        }
      } catch (err) {
        if (gen !== configGenRef.current || ctrl?.signal.aborted || (err instanceof Error && err.name === 'AbortError')) {
          return;
        }
        setSelectedConfig({});
      }
    },
    [targetClientId],
  );

  useEffect(() => {
    if (detailOpen && selectedSourceId) {
      void loadSourceConfig(selectedSourceId);
    }
    return () => {
      configAbortRef.current?.abort();
      configGenRef.current += 1;
    };
  }, [detailOpen, selectedSourceId, loadSourceConfig]);

  const handleSelectSource = (sourceId: string) => {
    if (selectedSourceId === sourceId && detailOpen) {
      setDetailOpen(false);
      return;
    }
    setSelectedSourceId(sourceId);
    setDetailOpen(true);
  };

  const handleBridgeSave = async (sourceId: string, payload: Record<string, unknown>) => {
    if (!bridgeConnected) {
      notify('请先点击顶部「连接我的电脑」完成本机连接（账号仅保存于你的电脑）。', 'warning');
      setSetupOpen(true);
      return;
    }
    setMutating(true);
    try {
      const res = await fetch(
        withBase(`/api/server/data-bridge/sources/${encodeURIComponent(sourceId)}/configuration`),
        {
          method: 'PUT',
          credentials: 'same-origin',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            client_id: broadcastAll ? null : targetClientId,
            broadcast: broadcastAll,
            payload,
          }),
        },
      );
      const body = (await res.json().catch(() => ({}))) as {
        configuration?: Record<string, unknown>;
        synced_devices?: Array<{ device_name?: string }>;
        failed_devices?: Array<{ device_name?: string; client_id?: string; error?: string }>;
        error?: { code?: string; message?: string };
      };
      if (!res.ok) {
        const code = body.error?.code || '';
        const text =
          code === 'local_data_bridge_offline' || code === 'bridge_device_offline'
            ? '请先点击顶部「连接我的电脑」完成本机连接（账号仅保存于你的电脑）。'
            : code === 'bridge_upgrade_required'
              ? '当前电脑客户端版本较旧，请点击顶部「管理本机」升级至最新版。'
              : body.error?.message || '本机保存配置失败，请重试。';
        notify(text, 'error');
        return;
      }
      if (body.configuration) setSelectedConfig(body.configuration);
      const syncedCount = body.synced_devices?.length || 1;
      const failedCount = body.failed_devices?.length || 0;
      if (failedCount > 0) {
        notify(
          `已同步保存到 ${syncedCount} 台设备，另有 ${failedCount} 台同步失败（请检查客户端是否在线或需升级至 v2.5.0）。`,
          'warning',
        );
      } else {
        notify(
          syncedCount > 1 ? `已同步保存到 ${syncedCount} 台在线设备本机。` : '已加密保存到你的本机配置。',
          'success',
        );
      }
      await loadSources();
    } catch {
      notify('保存失败，请检查网络连接。', 'error');
    } finally {
      setMutating(false);
    }
  };

  const handleBridgeRemove = async (sourceId: string) => {
    if (!bridgeConnected) {
      notify('请先点击顶部「连接我的电脑」完成本机连接（账号仅保存于你的电脑）。', 'warning');
      setSetupOpen(true);
      return;
    }
    setMutating(true);
    try {
      const res = await fetch(
        withBase(`/api/server/data-bridge/sources/${encodeURIComponent(sourceId)}/configuration`),
        {
          method: 'DELETE',
          credentials: 'same-origin',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            client_id: broadcastAll ? null : targetClientId,
            broadcast: broadcastAll,
          }),
        },
      );
      const body = (await res.json().catch(() => ({}))) as {
        synced_devices?: Array<{ device_name?: string }>;
        failed_devices?: Array<{ device_name?: string; client_id?: string; error?: string }>;
        error?: { code?: string; message?: string };
      };
      if (!res.ok) {
        notify(body.error?.message || '清除本机配置失败，请确认本机连接在线。', 'error');
        return;
      }
      setSelectedConfig({ source_id: sourceId, configured: false, secret_configured: false });
      const syncedCount = body.synced_devices?.length || 1;
      const failedCount = body.failed_devices?.length || 0;
      if (failedCount > 0) {
        notify(
          `已清除 ${syncedCount} 台设备的本机凭据，另有 ${failedCount} 台清除失败。`,
          'warning',
        );
      } else {
        notify(
          syncedCount > 1 ? `已清除 ${syncedCount} 台在线设备的该数据源凭据。` : '已清除本机保存的该数据源凭据。',
          'success',
        );
      }
      await loadSources();
    } catch {
      notify('清除本机配置失败，请检查网络。', 'error');
    } finally {
      setMutating(false);
    }
  };

  const handleBridgeProbe = async (sourceId: string, mode: 'probe' | 'verify') => {
    if (!bridgeConnected) {
      notify('请先点击顶部「连接我的电脑」完成本机连接（账号仅保存于你的电脑）。', 'warning');
      setSetupOpen(true);
      return;
    }
    setMutating(true);
    try {
      const res = await fetch(
        withBase(`/api/server/data-bridge/sources/${encodeURIComponent(sourceId)}/probe`),
        {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ client_id: targetClientId, mode }),
        },
      );
      const body = (await res.json().catch(() => ({}))) as {
        status?: string;
        message?: string;
        authorization_check?: Record<string, unknown>;
        error?: { code?: string; message?: string };
      };
      if (!res.ok) {
        const code = body.error?.code || '';
        notify(
          code === 'bridge_upgrade_required'
            ? '当前电脑客户端版本较旧，请点击顶部「管理本机」升级后重试。'
            : body.error?.message || '本机连接测试失败。',
          'error',
        );
        return;
      }
      if (body.authorization_check) {
        setSelectedConfig((prev) => ({ ...(prev || {}), authorization_check: body.authorization_check }));
      }
      notify(body.message || (body.status === 'ok' ? '本机连接测试通过。' : '本机测试未通过，请检查配置。'), body.status === 'ok' ? 'success' : 'warning');
      await loadSources();
    } catch {
      notify('本机测试失败，请检查网络。', 'error');
    } finally {
      setMutating(false);
    }
  };

  const handleRefreshAll = () => {
    if (!bridgeConnected) {
      notify('请先点击顶部「连接我的电脑」完成本机连接（账号仅保存于你的电脑）。', 'warning');
    }
    void loadSources();
  };

  if (!catalog && loading) {
    return <StateView variant="loading" layout="cards" title="正在读取数据源目录…" />;
  }
  if (!catalog && errorMessage) {
    return (
      <StateView
        variant="error"
        title="无法加载数据源目录"
        action={
          <Button variant="primary" size="sm" onClick={() => void loadSources()}>
            重试
          </Button>
        }
      >
        {errorMessage}
      </StateView>
    );
  }
  if (!catalog?.sources) {
    return <StateView variant="loading" layout="cards" title="正在读取数据源目录…" />;
  }

  return (
    <DataSourcesSettingsTab
      connections={catalog}
      selectedConnectionId={selectedSourceId}
      connectionDetailOpen={detailOpen}
      selectedConnectionConfiguration={selectedConfig}
      busy={loading || mutating}
      onRemoveConnection={(id) => void handleBridgeRemove(id)}
      onSelectSource={handleSelectSource}
      onRefreshAll={handleRefreshAll}
      bridgeMode
      bridgeConnected={bridgeConnected}
      onBridgeSave={handleBridgeSave}
      onBridgeProbe={handleBridgeProbe}
      topSlot={
        <LocalBridgeStatusBar
          required
          mcpEnabled={mcpEnabled}
          bridge={bridge}
          loading={loading}
          selectedTarget={effectiveSelectedTarget}
          onSelectTarget={setSelectedTarget}
          onRefresh={() => void loadSources()}
          setupOpen={setupOpen}
          onSetupOpenChange={setSetupOpen}
        />
      }
    />
  );
}

const WAREHOUSE_TLS_OPTIONS = [
  ['verify-full', '校验证书与主机名'],
  ['require', '本机 TLS'],
  ['disable', '仅本机连接'],
] as const;

interface KnowledgeStatusData {
  enabled?: boolean;
  configured?: boolean;
  workspace_id?: string | null;
  user_id?: string | null;
  connectivity?: string;
  sync?: {
    configured?: boolean;
    enabled?: boolean;
    source_root?: string;
    knowledge_base_id?: string;
    running?: boolean;
    last_scan_at?: string | null;
    last_scan_result?: string | null;
    last_error?: string | null;
    current_count?: number;
    pending_count?: number;
    error_count?: number;
    items?: Array<{ path?: string; state?: string; error?: string | null; size?: number }>;
  };
}

interface WarehouseStatusData {
  configured?: boolean;
  enabled?: boolean;
  profile_id?: string | null;
  password_configured?: boolean;
  health?: string;
  failure_code?: string | null;
  configuration?: {
    host?: string;
    port?: number;
    database?: string;
    user?: string;
    sslmode?: string;
  };
}

type KnowledgeNoticeState = { tone: 'success' | 'danger'; text: string } | null;

function KnowledgeAndStorageTab({
  connections,
  selectedConnectionId,
  connectionDetailOpen,
  selectedConnectionConfiguration,
  busy,
  onSaveConnectionSilent,
  onRemoveConnection,
  showLocalBridgeReports = false,
}: {
  connections?: SettingsWorkbenchProps['connections'];
  selectedConnectionId?: string;
  connectionDetailOpen?: boolean;
  selectedConnectionConfiguration?: Record<string, unknown> | null;
  busy: boolean;
  onSaveConnectionSilent?: (sourceId: string, payload: Record<string, unknown>) => Promise<void> | void;
  onRemoveConnection?: (sourceId: string) => void;
  showLocalBridgeReports?: boolean;
}) {
  const [knowledge, setKnowledge] = useState<KnowledgeStatusData | null>(null);
  const [knowledgeLoading, setKnowledgeLoading] = useState(true);
  const [knowledgeActionBusy, setKnowledgeActionBusy] = useState(false);
  const [knowledgeNotice, setKnowledgeNotice] = useState<KnowledgeNoticeState>(null);
  const [loginOpen, setLoginOpen] = useState(false);
  const [filesOpen, setFilesOpen] = useState(false);
  const [wkStatusFilter, setWkStatusFilter] = useState<'all' | 'current' | 'error' | 'pending'>('all');
  const [wkEmail, setWkEmail] = useState('');
  const [wkPassword, setWkPassword] = useState('');

  const [warehouse, setWarehouse] = useState<WarehouseStatusData | null>(null);
  const [warehouseBusy, setWarehouseBusy] = useState(false);
  const [warehouseNotice, setWarehouseNotice] = useState<KnowledgeNoticeState>(null);
  const [whOpen, setWhOpen] = useState(false);
  const [whHost, setWhHost] = useState('127.0.0.1');
  const [whPort, setWhPort] = useState('55432');
  const [whDb, setWhDb] = useState('rwb_market_research');
  const [whUser, setWhUser] = useState('research');
  const [whTls, setWhTls] = useState('verify-full');
  const [whPassword, setWhPassword] = useState('');

  const fetchKnowledge = async () => {
    setKnowledgeLoading(true);
    try {
      const res = await fetch('/api/research/knowledge', { credentials: 'same-origin' });
      if (res.ok) setKnowledge(await res.json());
    } catch {
      // ignore network error in offline tests
    } finally {
      setKnowledgeLoading(false);
    }
  };

  const fetchWarehouse = async () => {
    setWarehouseBusy(true);
    try {
      const res = await fetch('/api/research/data/warehouse', { credentials: 'same-origin' });
      if (res.ok) {
        const data: WarehouseStatusData = await res.json();
        setWarehouse(data);
        const cfg = data.configuration || {};
        if (cfg.host) setWhHost(String(cfg.host));
        if (cfg.port) setWhPort(String(cfg.port));
        if (cfg.database) setWhDb(String(cfg.database));
        if (cfg.user) setWhUser(String(cfg.user));
        if (cfg.sslmode) setWhTls(String(cfg.sslmode));
      }
    } catch {
      // ignore
    } finally {
      setWarehouseBusy(false);
    }
  };

  useEffect(() => {
    void fetchKnowledge();
    void fetchWarehouse();
  }, []);

  const handleKnowledgeLogin = async (event: FormEvent) => {
    event.preventDefault();
    if (!wkEmail.trim() || !wkPassword) return;
    setKnowledgeActionBusy(true);
    setKnowledgeNotice(null);
    try {
      const res = await fetch('/api/research/knowledge/login', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-Research-User-Action': '?1' },
        body: JSON.stringify({ email: wkEmail.trim(), password: wkPassword }),
      });
      setWkPassword('');
      if (res.ok) {
        setKnowledge(await res.json());
        setLoginOpen(false);
        setKnowledgeNotice({ tone: 'success', text: 'WeKnora 账号已绑定。' });
      } else {
        const errData = await res.json().catch(() => null);
        const detail = String(errData?.detail || errData?.message || '');
        setKnowledgeNotice({
          tone: 'danger',
          text:
            knowledge?.enabled === false
              ? '当前临时预览服务未启用 WeKnora 入口，部署到 8088 常驻服务后即可登录绑定。'
              : detail || `登录绑定失败（HTTP ${res.status}），请核对邮箱与密码。`,
        });
      }
    } catch {
      setKnowledgeNotice({ tone: 'danger', text: '连接 WeKnora 服务失败。' });
    } finally {
      setKnowledgeActionBusy(false);
    }
  };

  const handleToggleKnowledgeSync = async (nextEnabled: boolean) => {
    const kbId = knowledge?.sync?.knowledge_base_id || '';
    if (!kbId) {
      setKnowledgeNotice({ tone: 'danger', text: '请先在 WeKnora 绑定目标知识库。' });
      return;
    }
    setKnowledgeActionBusy(true);
    setKnowledgeNotice(null);
    try {
      const res = await fetch('/api/research/knowledge/sync/config', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-Research-User-Action': '?1' },
        body: JSON.stringify({ knowledge_base_id: kbId, enabled: nextEnabled }),
      });
      if (res.ok) {
        setKnowledge(await res.json());
        setKnowledgeNotice({
          tone: 'success',
          text: nextEnabled ? '已启用目录自动同步。' : '已暂停目录自动同步。',
        });
      } else {
        setKnowledgeNotice({ tone: 'danger', text: '更新目录同步配置失败，请重试。' });
      }
    } catch {
      setKnowledgeNotice({ tone: 'danger', text: '连接 WeKnora 服务失败。' });
    } finally {
      setKnowledgeActionBusy(false);
    }
  };

  const handleScanKnowledge = async () => {
    setKnowledgeActionBusy(true);
    setKnowledgeNotice(null);
    try {
      const res = await fetch('/api/research/knowledge/sync/scan', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-Research-User-Action': '?1' },
        body: JSON.stringify({}),
      });
      if (res.ok) {
        setKnowledge(await res.json());
        setKnowledgeNotice({ tone: 'success', text: '已完成一次目录扫描。' });
      } else {
        setKnowledgeNotice({ tone: 'danger', text: '扫描未完成，请检查 WeKnora 凭据或服务状态。' });
      }
    } catch {
      setKnowledgeNotice({ tone: 'danger', text: '连接 WeKnora 服务失败。' });
    } finally {
      setKnowledgeActionBusy(false);
    }
  };

  const handleSaveWarehouse = async (event: FormEvent) => {
    event.preventDefault();
    setWarehouseBusy(true);
    setWarehouseNotice(null);
    try {
      const payload: Record<string, unknown> = {
        operation: 'save',
        configuration: {
          host: whHost.trim() || '127.0.0.1',
          port: Number(whPort) || 55432,
          database: whDb.trim() || 'rwb_market_research',
          user: whUser.trim() || 'research',
          sslmode: whTls,
          ...(whPassword ? { password: whPassword } : {}),
        },
      };
      const res = await fetch('/api/research/data/warehouse', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-Research-User-Action': '?1' },
        body: JSON.stringify(payload),
      });
      setWhPassword('');
      if (res.ok) {
        setWarehouse(await res.json());
        setWarehouseNotice({ tone: 'success', text: '研究数据仓库配置已保存。' });
      } else {
        setWarehouseNotice({ tone: 'danger', text: '保存失败，请检查配置参数。' });
      }
    } catch {
      setWarehouseNotice({ tone: 'danger', text: '无法连接到研究数据仓库接口。' });
    } finally {
      setWarehouseBusy(false);
    }
  };

  const mysqlSource = (((connections?.sources || []) as unknown as DataSourceRecord[]).find((s) => s.id === 'mysql')) || null;
  const mysqlSelected = Boolean(mysqlSource && mysqlSource.id === selectedConnectionId);
  const mysqlExpanded = Boolean(mysqlSelected && connectionDetailOpen);
  const mysqlStatus = mysqlSource ? dataSourceStatusMeta(mysqlSource) : { label: '未配置', tone: 'muted' as const };

  const wkSync = knowledge?.sync;
  const wkItems = (wkSync?.items || []).filter((item) => item.state !== 'withdrawn');
  const wkCurrentItems = wkItems.filter((item) => item.state === 'current');
  const wkErrorItems = wkItems.filter((item) => item.state === 'error');
  const wkPendingItems = wkItems.filter((item) => item.state !== 'current' && item.state !== 'error');
  const filteredWkItems =
    wkStatusFilter === 'current'
      ? wkCurrentItems
      : wkStatusFilter === 'error'
        ? wkErrorItems
        : wkStatusFilter === 'pending'
          ? wkPendingItems
          : wkItems;

  const renderNoticeBanner = (notice: KnowledgeNoticeState, attrName: string) => {
    if (!notice) return null;
    const toneClass = notice.tone === 'success' ? 'is-live' : 'is-danger';
    return (
      <div
        className={`rwb-sp-substatus ${toneClass}`}
        role={notice.tone === 'danger' ? 'alert' : 'status'}
        {...{ [attrName]: notice.tone }}
      >
        <span className={`rwb-sp-dot ${toneClass}`} aria-hidden="true" />
        <span>{notice.text}</span>
      </div>
    );
  };
  const wkTone =
    knowledge?.connectivity === 'healthy' || knowledge?.enabled
      ? 'live'
      : knowledge?.connectivity === 'authentication_required'
        ? 'danger'
        : knowledge?.configured
          ? 'configured'
          : 'muted';
  const wkStatusLabel =
    knowledge?.connectivity === 'healthy'
      ? '已连接'
      : knowledge?.connectivity === 'authentication_required'
        ? '需重新登录'
        : knowledge?.configured
          ? '已绑定'
          : '未配置';

  const whStatusLabel = warehouse?.enabled ? '已启用' : warehouse?.configured ? '已配置' : '未配置';
  const whTone = warehouse?.enabled ? 'live' : warehouse?.configured ? 'configured' : 'muted';

  return (
    <div className="rwb-settings-stack" data-settings-knowledge-group="">
      {showLocalBridgeReports ? <LocalBridgeReportsDirCard /> : null}
      <div className="rwb-sp-group" data-research-knowledge-root="native">
        <div className="rwb-sp-group-header">
          <h2 className="rwb-sp-group-title">研报知识库 · WeKnora</h2>
        </div>
        <div className="rwb-sp-card">
          <div className={`rwb-sp-ds-item${loginOpen ? ' is-open' : ''}`}>
            <button
              type="button"
              className="rwb-sp-row rwb-sp-ds-row"
              onClick={() => setLoginOpen((prev) => !prev)}
              aria-expanded={loginOpen}
            >
              <div className="rwb-sp-ds-left">
                <span className="rwb-sp-ds-avatar has-icon is-padded" aria-hidden="true">
                  <img src="/static/icons/sources/weknora.png" alt="" className="rwb-sp-ds-avatar-img is-contain" />
                </span>
                <div className="rwb-sp-row-copy">
                  <span className="rwb-sp-row-title">WeKnora 账号绑定</span>
                  <span className="rwb-sp-row-desc">
                    {knowledgeLoading
                      ? '正在读取绑定状态…'
                      : knowledge?.workspace_id
                        ? `空间 ${knowledge.workspace_id} · 用于管理研报入库与原文引用检索`
                        : '绑定已有 WeKnora 账号，同步本地研报资料'}
                  </span>
                </div>
              </div>
              <div className="rwb-sp-ds-right">
                <span className={`rwb-sp-status-pill is-${wkTone}`}>
                  <span className={`rwb-sp-dot is-${wkTone}`} aria-hidden="true" />
                  <span>{wkStatusLabel}</span>
                </span>
                <ShellIcon
                  name="chevronDown"
                  className={`rwb-sp-collapsible-chevron${loginOpen ? ' is-rotated' : ''}`}
                />
              </div>
            </button>
            {loginOpen ? (
              <div className="rwb-sp-subpanel">
                {renderNoticeBanner(knowledgeNotice, 'data-knowledge-notice-tone')}
                <form className="rwb-sp-subform" onSubmit={handleKnowledgeLogin} autoComplete="off">
                  <div className="rwb-sp-row">
                    <div className="rwb-sp-row-copy">
                      <label className="rwb-sp-row-title" htmlFor="wk-email">WeKnora 邮箱与密码</label>
                      <span className="rwb-sp-row-desc">密码仅用于本次换取本机凭据，不会保存在浏览器或日志中。</span>
                    </div>
                    <div className="rwb-sp-row-control rwb-sp-inline-pair">
                      <input
                        id="wk-email"
                        type="email"
                        className="rwb-sp-compact-input"
                        value={wkEmail}
                        onChange={(event) => setWkEmail(event.target.value)}
                        placeholder="WeKnora 邮箱"
                      />
                      <input
                        type="password"
                        className="rwb-sp-compact-input"
                        value={wkPassword}
                        onChange={(event) => setWkPassword(event.target.value)}
                        placeholder="密码"
                      />
                    </div>
                  </div>
                  <div className="rwb-sp-subactions">
                    <div className="rwb-sp-subactions-left">
                      <RefreshButton
                        size="sm"
                        iconOnly
                        label="刷新状态"
                        loading={Boolean(knowledgeActionBusy)}
                        disabled={knowledgeActionBusy}
                        onClick={() => void fetchKnowledge()}
                      />
                      <button
                        type="submit"
                        className="rwb-sp-btn is-primary"
                        disabled={knowledgeActionBusy || !wkEmail.trim() || !wkPassword}
                      >
                        {knowledgeActionBusy ? '绑定中…' : '登录并绑定'}
                      </button>
                    </div>
                  </div>
                </form>
              </div>
            ) : null}
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-ds-left">
              <span className="rwb-sp-ds-avatar" aria-hidden="true">
                <ShellIcon name="folder" className="rwb-sp-ds-svg-icon" />
              </span>
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-title">本地研报同步目录</span>
                <span className="rwb-sp-row-desc">
                  {wkSync?.source_root || '/Volumes/WorkDisk/Data/RWB/knowledge-inbox'}（支持 PDF / Word / Markdown，单文件 ≤ 8 MiB）
                </span>
              </div>
            </div>
            <div className="rwb-sp-row-control">
              <button
                type="button"
                className="rwb-sp-btn"
                disabled={knowledgeActionBusy || !wkSync?.configured}
                onClick={() => void handleScanKnowledge()}
              >
                {knowledgeActionBusy ? '扫描中…' : '扫描一次'}
              </button>
              <ToggleSwitch
                checked={Boolean(wkSync?.enabled)}
                label="启用目录自动同步"
                disabled={knowledgeActionBusy || !wkSync?.configured}
                onChange={(event) => void handleToggleKnowledgeSync(event.target.checked)}
              />
            </div>
          </div>

          {!loginOpen ? renderNoticeBanner(knowledgeNotice, 'data-knowledge-notice-tone') : null}

          <div className={`rwb-sp-ds-item${filesOpen ? ' is-open' : ''}`}>
            <button
              type="button"
              className="rwb-sp-row rwb-sp-ds-row"
              onClick={() => setFilesOpen((prev) => !prev)}
              aria-expanded={filesOpen}
            >
              <div className="rwb-sp-ds-left">
                <span className="rwb-sp-ds-avatar" aria-hidden="true">
                  <ShellIcon name="layers" className="rwb-sp-ds-svg-icon" />
                </span>
                <div className="rwb-sp-row-copy">
                  <span className="rwb-sp-row-title">资料入库状态</span>
                  <span className="rwb-sp-row-desc">
                    可检索 {wkSync?.current_count ?? 0} · 等待处理 {wkSync?.pending_count ?? 0} · 失败 {wkSync?.error_count ?? 0}
                  </span>
                </div>
              </div>
              <div className="rwb-sp-ds-right">
                <span className="rwb-sp-status-pill">{wkItems.length} 个文件</span>
                <ShellIcon
                  name="chevronDown"
                  className={`rwb-sp-collapsible-chevron${filesOpen ? ' is-rotated' : ''}`}
                />
              </div>
            </button>
            {filesOpen ? (
              <div className="rwb-sp-subpanel">
                {wkItems.length > 5 ? (
                  <div className="rwb-sp-ds-filter-bar" role="tablist" aria-label="资料状态筛选">
                    {(
                      [
                        ['all', '全部', wkItems.length],
                        ['current', '可检索', wkCurrentItems.length],
                        ['error', '失败', wkErrorItems.length],
                        ['pending', '待处理', wkPendingItems.length],
                      ] as const
                    ).map(([id, label, count]) => {
                      const active = wkStatusFilter === id;
                      return (
                        <button
                          key={id}
                          type="button"
                          role="tab"
                          aria-selected={active}
                          data-wk-status-filter={id}
                          className={`rwb-sp-ds-filter-pill${active ? ' is-active' : ''}`}
                          onClick={() => setWkStatusFilter(id)}
                        >
                          <span>{label}</span>
                          <span className="rwb-sp-ds-filter-count">{count}</span>
                        </button>
                      );
                    })}
                  </div>
                ) : null}
                <div className="rwb-sp-file-list">
                  {filteredWkItems.length ? (
                    filteredWkItems.map((item) => (
                      <div key={item.path} className="rwb-sp-file-row">
                        <div className="rwb-sp-file-main">
                          <span className="rwb-sp-file-name">{item.path}</span>
                          <span
                            className={`rwb-sp-status-pill is-${
                              item.state === 'current' ? 'live' : item.state === 'error' ? 'danger' : 'muted'
                            }`}
                          >
                            {item.state === 'current'
                              ? '可检索'
                              : item.state === 'error'
                                ? '失败'
                                : item.state === 'pending'
                                  ? '待处理'
                                  : item.state}
                          </span>
                        </div>
                        {item.state === 'error' && item.error ? (
                          <span className="rwb-sp-file-error">{item.error}</span>
                        ) : null}
                      </div>
                    ))
                  ) : (
                    <span className="rwb-sp-row-desc">
                      {wkItems.length ? '当前筛选下暂无文件。' : '当前目录暂无活跃资料文件。'}
                    </span>
                  )}
                </div>
              </div>
            ) : null}
          </div>
        </div>
      </div>

      <div className="rwb-sp-group" data-research-warehouse-root="native">
        <div className="rwb-sp-group-header">
          <h2 className="rwb-sp-group-title">数据库与研究仓</h2>
        </div>
        <div className="rwb-sp-card">
          <div className={`rwb-sp-ds-item${whOpen ? ' is-open' : ''}`}>
            <button
              type="button"
              className="rwb-sp-row rwb-sp-ds-row"
              onClick={() => setWhOpen((prev) => !prev)}
              aria-expanded={whOpen}
            >
              <div className="rwb-sp-ds-left">
                <span className="rwb-sp-ds-avatar has-icon is-padded" aria-hidden="true">
                  <img src="/static/icons/sources/postgresql.svg" alt="" className="rwb-sp-ds-avatar-img is-contain" />
                </span>
                <div className="rwb-sp-row-copy">
                  <span className="rwb-sp-row-title">研究数据仓库 · PostgreSQL</span>
                  <span className="rwb-sp-row-desc">
                    本地金融数据仓，沉淀行情与财务历史快照、保留原件与冻结版本。
                  </span>
                </div>
              </div>
              <div className="rwb-sp-ds-right">
                <span className={`rwb-sp-status-pill is-${whTone}`}>
                  <span className={`rwb-sp-dot is-${whTone}`} aria-hidden="true" />
                  <span>{whStatusLabel}</span>
                </span>
                <ShellIcon
                  name="chevronDown"
                  className={`rwb-sp-collapsible-chevron${whOpen ? ' is-rotated' : ''}`}
                />
              </div>
            </button>
            {whOpen ? (
              <div className="rwb-sp-subpanel">
                {renderNoticeBanner(warehouseNotice, 'data-warehouse-notice-tone')}
                <form className="rwb-sp-subform" onSubmit={handleSaveWarehouse} autoComplete="off">
                  <div className="rwb-sp-row">
                    <div className="rwb-sp-row-copy">
                      <label className="rwb-sp-row-title" htmlFor="wh-host">主机与端口</label>
                      <span className="rwb-sp-row-desc">默认使用独立 55432 端口，避免占用常规 5432 实例。</span>
                    </div>
                    <div className="rwb-sp-row-control rwb-sp-inline-pair">
                      <input id="wh-host" className="rwb-sp-compact-input" value={whHost} onChange={(e) => setWhHost(e.target.value)} />
                      <input type="number" className="rwb-sp-compact-input is-port" value={whPort} onChange={(e) => setWhPort(e.target.value)} />
                    </div>
                  </div>
                  <div className="rwb-sp-row">
                    <div className="rwb-sp-row-copy">
                      <label className="rwb-sp-row-title" htmlFor="wh-db">数据库名与用户名</label>
                      <span className="rwb-sp-row-desc">仅允许独立的 rwb_market_* 专用库。</span>
                    </div>
                    <div className="rwb-sp-row-control rwb-sp-inline-pair">
                      <input id="wh-db" className="rwb-sp-compact-input is-wide" value={whDb} onChange={(e) => setWhDb(e.target.value)} />
                      <input className="rwb-sp-compact-input" value={whUser} onChange={(e) => setWhUser(e.target.value)} />
                    </div>
                  </div>
                  <div className="rwb-sp-row">
                    <div className="rwb-sp-row-copy">
                      <span className="rwb-sp-row-title">TLS 模式与密码</span>
                      <span className="rwb-sp-row-desc">密码仅存本机凭据库，本机受信任 socket 可留空。</span>
                    </div>
                    <div className="rwb-sp-row-control rwb-sp-inline-pair">
                      <SettingsSelect
                        id="wh-tls-select"
                        name="wh_tls"
                        label="TLS 模式"
                        value={whTls}
                        options={WAREHOUSE_TLS_OPTIONS}
                        onChange={setWhTls}
                      />
                      <input
                        type="password"
                        className="rwb-sp-compact-input"
                        value={whPassword}
                        onChange={(e) => setWhPassword(e.target.value)}
                        placeholder={warehouse?.password_configured ? '已保存' : '密码（可留空）'}
                      />
                    </div>
                  </div>
                  <div className="rwb-sp-subactions">
                    <div className="rwb-sp-subactions-left">
                      <RefreshButton
                        size="sm"
                        iconOnly
                        label="刷新状态"
                        loading={Boolean(warehouseBusy)}
                        disabled={warehouseBusy}
                        onClick={() => void fetchWarehouse()}
                      />
                      <button
                        type="submit"
                        className="rwb-sp-btn is-icon is-primary"
                        aria-label="保存配置"
                        data-tooltip="保存配置"
                        disabled={warehouseBusy}
                      >
                        <ShellIcon name={warehouseBusy ? 'spinner' : 'save'} />
                      </button>
                    </div>
                  </div>
                </form>
              </div>
            ) : null}
          </div>

          {mysqlSource ? (
            <div className={`rwb-sp-ds-item${mysqlExpanded ? ' is-open' : ''}`}>
              <button
                type="button"
                className="rwb-sp-row rwb-sp-ds-row"
                data-connection-select="mysql"
                aria-pressed={mysqlSelected}
                aria-expanded={mysqlExpanded}
              >
                <div className="rwb-sp-ds-left">
                  <span className="rwb-sp-ds-avatar has-icon is-padded" aria-hidden="true">
                    <img src="/static/icons/sources/mysql.svg" alt="" className="rwb-sp-ds-avatar-img is-contain" loading="lazy" />
                  </span>
                  <div className="rwb-sp-row-copy">
                    <span className="rwb-sp-row-title">用户 MySQL 数据库</span>
                    <span className="rwb-sp-row-desc">连接自有只读 MySQL 实例，供研究任务直接查询外部业务表。</span>
                  </div>
                </div>
                <div className="rwb-sp-ds-right">
                  <span className={`rwb-sp-status-pill is-${mysqlStatus.tone}`}>
                    <span className={`rwb-sp-dot is-${mysqlStatus.tone}`} aria-hidden="true" />
                    <span>{mysqlStatus.label}</span>
                  </span>
                  <ShellIcon
                    name="chevronDown"
                    className={`rwb-sp-collapsible-chevron${mysqlExpanded ? ' is-rotated' : ''}`}
                  />
                </div>
              </button>
              {mysqlExpanded ? (
                <DataSourceInlineEditor
                  source={mysqlSource}
                  configuration={selectedConnectionConfiguration || null}
                  busy={busy}
                  onSaveConnectionSilent={onSaveConnectionSilent}
                  onRemoveConnection={onRemoveConnection}
                />
              ) : null}
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}

const LOCAL_ITEM_META: Record<
  string,
  {
    name: string;
    icon?: string;
    svgIcon?: string;
    verifyTarget?: 'excel' | 'word' | 'powerpoint' | 'wind_excel';
    sourceLink?: string;
    desc: string;
  }
> = {
  research_web_service: {
    name: 'Research Web 本机服务',
    svgIcon: 'activity',
    desc: '本机网页与 Python 运行时正在回环地址在线运行。',
  },
  excel_app: {
    name: 'Microsoft Excel',
    icon: '/static/icons/sources/local_excel.png',
    verifyTarget: 'excel',
    desc: '本机表格生成、财务模型导出与公式校验。',
  },
  word_app: {
    name: 'Microsoft Word',
    icon: '/static/icons/sources/local_word.png',
    verifyTarget: 'word',
    desc: '本机研报排版与 DOCX 文档读写。',
  },
  powerpoint_app: {
    name: 'Microsoft PowerPoint',
    icon: '/static/icons/sources/local_ppt.png',
    verifyTarget: 'powerpoint',
    desc: '本机路演 PPT 幻灯片生成与导出。',
  },
  wind_terminal: {
    name: 'Wind 金融终端',
    icon: '/static/icons/sources/wind.png',
    sourceLink: '#/settings/data',
    desc: '复用本机已登录万得终端会话。',
  },
  wind_excel_addin: {
    name: 'Wind Excel 插件',
    icon: '/static/icons/sources/wind.png',
    verifyTarget: 'wind_excel',
    desc: '通过本机 Excel 调用万得函数与数据提取。',
  },
  chrome_app: {
    name: 'Google Chrome',
    icon: '/static/icons/sources/local_chrome.png',
    desc: '支持受控网页浏览与登录态数据采集。',
  },
  edge_app: {
    name: 'Microsoft Edge',
    icon: '/static/icons/sources/local_edge.png',
    desc: '可选本机 Chromium 浏览器入口。',
  },
  folder_sync: {
    name: '全局资料库文件夹同步',
    svgIcon: 'folder',
    desc: '自动监听本机多目录资料变化并同步索引。',
  },
  excel_automation_bridge: {
    name: 'Excel 自动化桥',
    icon: '/static/icons/sources/local_excel.png',
    desc: '跨进程 Excel COM / AppleScript 桥接层。',
  },
  ifind_terminal: {
    name: 'iFinD 桌面终端',
    icon: '/static/icons/sources/ext_ths.png',
    desc: '同花顺 iFinD Windows 桌面终端本机集成。',
  },
  browser_extension: {
    name: 'Research Workbench 浏览器扩展',
    svgIcon: 'globe',
    desc: '一键剪藏网页研报与当前标签页上下文。',
  },
  local_mcp: {
    name: '本地 MCP 服务',
    svgIcon: 'plug',
    desc: '将本机工具以标准 MCP 协议暴露给外部客户端。',
  },
  local_lark_cli: {
    name: '飞书文档 / lark-cli',
    icon: '/static/icons/sources/channel_feishu.png',
    desc: '一键归档研报与晨会纪要到飞书云文档或多维表格。',
  },
  local_obsidian: {
    name: 'Obsidian',
    icon: '/static/icons/sources/local_obsidian.png',
    desc: '双向同步研究结论与框架卡片到本地笔记库。',
  },
  local_notion: {
    name: 'Notion',
    icon: '/static/icons/sources/local_notion.png',
    desc: '将专题研究与跟踪清单同步至 Notion 工作区。',
  },
  local_mlx_whisper: {
    name: '本地语音转写 · MLX Whisper',
    svgIcon: 'activity',
    desc: '本机离线转写业绩电话会与路演录音，自动生成纪要并入库。',
  },
  local_mineru_ocr: {
    name: 'PDF 深度解析 · MinerU / OCR',
    svgIcon: 'document',
    desc: '高保真提取扫描版财报与带复杂图表的卖方研报表格。',
  },
  local_wps: {
    name: 'WPS Office',
    icon: '/static/icons/sources/local_wps.png',
    desc: '国产办公套件文字、表格与演示文档本机读写。',
  },
  local_headless_export: {
    name: '无头文档导出 · Pandoc / LibreOffice',
    svgIcon: 'layers',
    desc: '后台静默将 Markdown 研报渲染为规范 PDF / DOCX / PPTX。',
  },
  local_futu_opend: {
    name: '富途 OpenD / IBKR 网关',
    icon: '/static/icons/sources/local_futu.png',
    desc: '连接本机券商网关获取港美股实时盘口与账户持仓同步。',
  },
  local_choice_terminal: {
    name: '东方财富 Choice 终端',
    icon: '/static/icons/sources/ext_eastmoney.png',
    desc: '复用本机 Choice 金融终端与 Excel 函数插件能力。',
  },
  local_bloomberg_terminal: {
    name: 'Bloomberg Terminal',
    icon: '/static/icons/sources/local_bloomberg.png',
    desc: '对接本机彭博终端桌面会话与数据提取。',
  },
};

const LOCAL_ROADMAP_ITEMS = [
  'local_lark_cli',
  'local_obsidian',
  'local_notion',
  'local_mlx_whisper',
  'local_mineru_ocr',
  'local_wps',
  'local_headless_export',
  'local_futu_opend',
  'local_choice_terminal',
  'local_bloomberg_terminal',
] as const;

const LOCAL_WINDOWS_ONLY_IDS = new Set([
  'ifind_terminal',
  'local_choice_terminal',
  'local_bloomberg_terminal',
]);

const LOCAL_PLANNED_IDS = new Set([
  'folder_sync',
  'excel_automation_bridge',
  'ifind_terminal',
  'browser_extension',
  'local_mcp',
]);

function formatLocalPlatform(platform?: string): string {
  const key = String(platform || '').toLowerCase();
  if (key === 'macos' || key === 'darwin') return 'macOS';
  if (key === 'windows' || key === 'win32') return 'Windows';
  if (key === 'linux') return 'Linux';
  return platform || '本机';
}

function localStatusMeta(
  itemId: string,
  rawStatus: string,
  bucket?: string,
): { label: string; tone: 'live' | 'warning' | 'danger' | 'muted' } {
  const s = String(rawStatus || '');
  if (itemId === 'chrome_app' || itemId === 'edge_app') {
    if (s.includes('未发现')) return { label: '未安装', tone: 'muted' };
    if (bucket === 'system_fault' || s.includes('故障')) return { label: '异常', tone: 'danger' };
    return { label: '已安装', tone: 'live' };
  }
  if (bucket === 'available' || s === '可用' || s === '在线') return { label: '可用', tone: 'live' };
  if (bucket === 'system_fault' || s.includes('失效') || s.includes('故障')) return { label: '验证已失效', tone: 'danger' };
  if (s.includes('待验证') || s.includes('待处理')) return { label: '待验证', tone: 'warning' };
  if (s.includes('未发现')) return { label: '未安装', tone: 'muted' };
  if (bucket === 'not_delivered' || s.includes('不适用') || s.includes('待配置')) return { label: '待实现', tone: 'muted' };
  return { label: s || '待检测', tone: 'muted' };
}

function LocalIntegrationsTab({
  localIntegrations,
  localVerificationTarget,
  onToggleOfficeAutoConsent,
  tabbit,
  tabbitError,
  tabbitErrorCode,
  tabbitErrorStatus,
  busy,
}: {
  localIntegrations: NonNullable<SettingsWorkbenchProps['localIntegrations']>;
  localVerificationTarget?: string;
  onToggleOfficeAutoConsent?: (currentlyEnabled: boolean) => void;
  tabbit: TabbitStatusData | null;
  tabbitError?: string;
  tabbitErrorCode?: string;
  tabbitErrorStatus?: number | null;
  busy: boolean;
}) {
  const [showPlanned, setShowPlanned] = useState(false);
  const [tabbitExpanded, setTabbitExpanded] = useState(false);
  const [expandedLocalId, setExpandedLocalId] = useState<string>('');

  const savedTabbit = tabbit?.saved_config || {};
  const [browserEnabled, setBrowserEnabled] = useState(Boolean(savedTabbit.browser_enabled ?? tabbit?.browser_enabled));
  const [webFetchEnabled, setWebFetchEnabled] = useState(Boolean(savedTabbit.web_fetch_enabled ?? tabbit?.web_fetch_enabled));
  const [instanceId, setInstanceId] = useState(String(savedTabbit.instance_id || tabbit?.selected_instance || tabbit?.instance_id || ''));

  useEffect(() => {
    setBrowserEnabled(Boolean(tabbit?.saved_config?.browser_enabled ?? tabbit?.browser_enabled));
    setWebFetchEnabled(Boolean(tabbit?.saved_config?.web_fetch_enabled ?? tabbit?.web_fetch_enabled));
    setInstanceId(String(tabbit?.saved_config?.instance_id || tabbit?.selected_instance || tabbit?.instance_id || ''));
  }, [
    tabbit?.saved_config?.browser_enabled,
    tabbit?.saved_config?.web_fetch_enabled,
    tabbit?.saved_config?.instance_id,
    tabbit?.browser_enabled,
    tabbit?.web_fetch_enabled,
    tabbit?.selected_instance,
    tabbit?.instance_id,
  ]);

  const items = Array.isArray(localIntegrations.items) ? localIntegrations.items : [];
  const statusItems = Array.isArray(localIntegrations.integration_status?.items)
    ? localIntegrations.integration_status!.items!
    : [];
  const statusById = new Map(statusItems.map((it) => [it.id, it]));

  const officeAutoEnabled = statusItems.some(
    (it) => ['excel_app', 'word_app', 'powerpoint_app'].includes(it.id) && it.details?.auto_probe_consent === true,
  );

  const isPlanned = (item: (typeof items)[number]) => {
    if (LOCAL_PLANNED_IDS.has(item.id)) return true;
    const st = statusById.get(item.id);
    if (st?.bucket === 'not_delivered') return true;
    return item.status === '不适用' || item.implemented === false || item.applicable === false;
  };

  const isMacHost = ['macos', 'darwin'].includes(String(localIntegrations.platform || '').toLowerCase());
  const officeItems = items.filter((it) => it.category === 'office' && it.id !== 'wind_terminal' && !isPlanned(it));
  const browserItems = items.filter((it) => it.category === 'browsers' && !isPlanned(it));
  const serviceItem = items.find((it) => it.id === 'research_web_service');
  const existingIds = new Set(items.map((it) => it.id));
  const roadmapRecords = LOCAL_ROADMAP_ITEMS.filter((id) => !existingIds.has(id)).map((id) => ({
    id,
    name: LOCAL_ITEM_META[id]?.name || id,
    status: '待实现',
    summary: LOCAL_ITEM_META[id]?.desc || '',
  }));
  const plannedItems = [
    ...items.filter((it) => isPlanned(it) && it.id !== 'browser_extension'),
    ...roadmapRecords,
  ];

  const activeItems = [...officeItems, ...browserItems, ...(serviceItem ? [serviceItem] : [])];
  const detectedCount = activeItems.filter((it) => !String(it.status || '').includes('未发现')).length;
  const availableCount = activeItems.filter((it) => {
    const st = statusById.get(it.id);
    const meta = localStatusMeta(it.id, it.status || '', st?.bucket);
    return meta.tone === 'live';
  }).length;

  const isTabbitTenantBlocked = tabbitErrorStatus === 403 || tabbitErrorCode === 'server_capability_disabled';
  const tabbitOnlineCount =
    typeof tabbit?.online_instances === 'number'
      ? tabbit.online_instances
      : Array.isArray(tabbit?.instances)
        ? tabbit.instances.filter((x) => x.online).length
        : 0;
  const tabbitSummary = tabbit
    ? `dsh-tabbit ${tabbit.plugin_version || '—'} · 浏览器 ${tabbit.browser_version || '未检测到'} · 在线实例 ${tabbitOnlineCount}`
    : tabbitError || '管理 Tabbit CLI 浏览器自动化与网页抓取能力。';

  const renderLocalRow = (item: (typeof items)[number], planned = false) => {
    const meta = LOCAL_ITEM_META[item.id] || { name: item.name || item.label || item.id, desc: item.summary || '' };
    const st = statusById.get(item.id);
    const badge =
      planned && isMacHost && LOCAL_WINDOWS_ONLY_IDS.has(item.id)
        ? { label: '仅 Windows', tone: 'muted' as const }
        : planned
          ? { label: '待实现', tone: 'muted' as const }
          : localStatusMeta(item.id, item.status || '', st?.bucket);
    const verifying = Boolean(meta.verifyTarget && localVerificationTarget === meta.verifyTarget);
    const needsAttention = !planned && (badge.tone === 'warning' || badge.tone === 'danger');
    const expanded = needsAttention && expandedLocalId === item.id;
    const rawDetails = { ...(item.details || {}), ...(st?.details || {}) };
    const failureMsg = String(rawDetails.failure_reason || rawDetails.error || rawDetails.remediation || '');
    const statusText = String(item.detail || item.summary || '');

    const rowInner = (
      <>
        <div className="rwb-sp-ds-left">
          <span className={`rwb-sp-ds-avatar${meta.icon ? ' has-icon' : ''}`} aria-hidden="true">
            {meta.icon ? (
              <img src={meta.icon} alt="" className="rwb-sp-ds-avatar-img" loading="lazy" />
            ) : (
              <ShellIcon name={meta.svgIcon || 'plug'} className="rwb-sp-ds-svg-icon" />
            )}
          </span>
          <div className="rwb-sp-row-copy">
            <span className="rwb-sp-row-title">{meta.name}</span>
            <span className="rwb-sp-row-desc">{meta.desc}</span>
          </div>
        </div>
        <div className="rwb-sp-ds-right">
          <span className={`rwb-sp-status-pill is-${badge.tone}`}>
            <span className={`rwb-sp-dot is-${badge.tone}`} aria-hidden="true" />
            <span>{badge.label}</span>
          </span>
          {needsAttention ? (
            <ShellIcon
              name="chevronDown"
              className={`rwb-sp-collapsible-chevron${expanded ? ' is-rotated' : ''}`}
            />
          ) : null}
        </div>
      </>
    );

    return (
      <div key={item.id} className={`rwb-sp-ds-item${expanded ? ' is-open' : ''}`}>
        {needsAttention ? (
          <button
            type="button"
            className="rwb-sp-row rwb-sp-ds-row"
            aria-expanded={expanded}
            onClick={() => setExpandedLocalId((prev) => (prev === item.id ? '' : item.id))}
          >
            {rowInner}
          </button>
        ) : (
          <div className="rwb-sp-row">{rowInner}</div>
        )}
        {expanded ? (
          <div className="rwb-sp-subpanel">
            <div className="rwb-sp-row">
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-desc">{failureMsg || statusText || `当前状态：${badge.label}`}</span>
              </div>
              {meta.verifyTarget ? (
                <button
                  type="button"
                  className="rwb-sp-btn"
                  data-local-integration-verify={meta.verifyTarget}
                  disabled={busy}
                >
                  {verifying ? '验证中…' : '验证本机调用'}
                </button>
              ) : null}
            </div>
          </div>
        ) : null}
      </div>
    );
  };

  return (
    <div className="rwb-settings-stack">
      {officeItems.length ? (
        <div className="rwb-sp-group">
          <div className="rwb-sp-group-header">
            <div className="rwb-sp-title-with-count">
              <h2 className="rwb-sp-group-title">Office 与金融插件</h2>
              <span className="rwb-sp-group-count">{officeItems.length}</span>
            </div>
            <RefreshButton
              size="sm"
              label="重新检测全部"
              loadingLabel="检测中…"
              loading={Boolean(busy)}
              disabled={busy}
              data-refresh=""
            />
          </div>
          <div className="rwb-sp-card">
            {officeItems.map((it) => renderLocalRow(it, false))}
          </div>
        </div>
      ) : null}

      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <div className="rwb-sp-title-with-count">
            <h2 className="rwb-sp-group-title">浏览器与自动化</h2>
            <span className="rwb-sp-group-count">{browserItems.length + 1}</span>
          </div>
        </div>
        <div className="rwb-sp-card">
          {browserItems.map((it) => renderLocalRow(it, false))}

          <div className={`rwb-sp-ds-item${tabbitExpanded ? ' is-open' : ''}`}>
            <button
              type="button"
              className="rwb-sp-row rwb-sp-ds-row"
              aria-expanded={tabbitExpanded}
              onClick={() => setTabbitExpanded((prev) => !prev)}
            >
              <div className="rwb-sp-ds-left">
                <span className="rwb-sp-ds-avatar has-icon" aria-hidden="true">
                  <img src="/static/icons/sources/local_tabbit.png" alt="" className="rwb-sp-ds-avatar-img" loading="lazy" />
                </span>
                <div className="rwb-sp-row-copy">
                  <span className="rwb-sp-row-title">Tabbit CLI</span>
                  <span className="rwb-sp-row-desc">{tabbitSummary}</span>
                </div>
              </div>
              <div className="rwb-sp-ds-right">
                <span className={`rwb-sp-status-pill ${savedTabbit.browser_enabled ? 'is-live' : ''}`}>
                  <span className={`rwb-sp-dot ${savedTabbit.browser_enabled ? 'is-live' : ''}`} aria-hidden="true" />
                  <span>{isTabbitTenantBlocked ? '已禁用' : savedTabbit.browser_enabled ? '已开启' : '已关闭'}</span>
                </span>
                <ShellIcon
                  name="chevronDown"
                  className={`rwb-sp-collapsible-chevron${tabbitExpanded ? ' is-rotated' : ''}`}
                />
              </div>
            </button>

            {tabbitExpanded ? (
              <div className="rwb-sp-subpanel">
                {isTabbitTenantBlocked ? (
                  <div className="rwb-sp-substatus">
                    <span>多用户租户模式下已禁用本机 Tabbit CLI 浏览器配置。</span>
                  </div>
                ) : (
                  <form id="tabbit-settings-form">
                    <input type="hidden" name="instance_id" value={instanceId} />
                    {tabbit?.restart_required ? (
                      <div className="rwb-sp-substatus">
                        <span className="rwb-sp-dot is-warning" aria-hidden="true" />
                        <span>配置已保存，研究任务空闲后重启 Runtime 生效。</span>
                      </div>
                    ) : null}
                    <div className="rwb-sp-row">
                      <div className="rwb-sp-row-copy">
                        <span className="rwb-sp-row-title">浏览器自动化</span>
                        <span className="rwb-sp-row-desc">允许 Agent 按任务调用本机 Tabbit 浏览器。</span>
                      </div>
                      <div className="rwb-sp-row-control">
                        <ToggleSwitch
                          name="browser_enabled"
                          label="浏览器自动化"
                          checked={browserEnabled}
                          onChange={(e) => {
                            const next = e.target.checked;
                            setBrowserEnabled(next);
                            if (!next) setWebFetchEnabled(false);
                          }}
                        />
                      </div>
                    </div>
                    <div className="rwb-sp-row">
                      <div className="rwb-sp-row-copy">
                        <span className="rwb-sp-row-title">Tabbit 接管 web_fetch</span>
                        <span className="rwb-sp-row-desc">使用真实浏览器登录态抓取受限网页。</span>
                      </div>
                      <div className="rwb-sp-row-control">
                        <ToggleSwitch
                          name="web_fetch_enabled"
                          label="Tabbit 接管 web_fetch"
                          checked={webFetchEnabled}
                          onChange={(e) => {
                            const next = e.target.checked;
                            setWebFetchEnabled(next);
                            if (next) setBrowserEnabled(true);
                          }}
                        />
                      </div>
                    </div>
                    <div className="rwb-sp-subactions">
                      <a
                        className="rwb-sp-row-desc rwb-sp-subactions-meta"
                        href="https://github.com/Tabbit-Browser/dsh-tabbit#readme"
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        安装说明 ↗
                      </a>
                      <div className="rwb-sp-subactions-left">
                        <RefreshButton
                          size="sm"
                          iconOnly
                          label="刷新诊断"
                          loading={Boolean(busy)}
                          disabled={busy}
                          data-tabbit-refresh=""
                        />
                        <button
                          type="submit"
                          className="rwb-sp-btn is-icon is-primary"
                          aria-label="保存配置"
                          data-tooltip="保存配置"
                          disabled={busy}
                        >
                          <ShellIcon name={busy ? 'spinner' : 'save'} />
                        </button>
                      </div>
                    </div>
                  </form>
                )}
              </div>
            ) : null}
          </div>
        </div>
      </div>

      {plannedItems.length ? (
        <div className="rwb-sp-group">
          <div className="rwb-sp-group-header">
            <div className="rwb-sp-title-with-count">
              <h2 className="rwb-sp-group-title">待实现</h2>
              <span className="rwb-sp-group-count">{plannedItems.length}</span>
            </div>
            <button
              type="button"
              className="rwb-sp-ds-group-toggle"
              aria-expanded={showPlanned}
              onClick={() => setShowPlanned((prev) => !prev)}
            >
              <span>{showPlanned ? '收起' : '展开全部'}</span>
              <ShellIcon
                name="chevronDown"
                className={`rwb-sp-collapsible-chevron${showPlanned ? ' is-rotated' : ''}`}
              />
            </button>
          </div>
          <div className="rwb-sp-card">
            {showPlanned ? (
              plannedItems.map((it) => renderLocalRow(it, true))
            ) : (
              <button
                type="button"
                className="rwb-sp-ds-public-summary"
                aria-expanded={false}
                onClick={() => setShowPlanned(true)}
              >
                <span>飞书文档、Obsidian、MLX Whisper、MinerU、WPS、富途 OpenD 等 {plannedItems.length} 项规划中能力</span>
                <span className="rwb-sp-status-pill">待实现</span>
              </button>
            )}
          </div>
        </div>
      ) : null}
    </div>
  );
}

const HOT_TIMEZONE_OPTIONS = [
  ['Asia/Shanghai', '北京时间（Asia/Shanghai）'],
  ['America/New_York', '美东时间（America/New_York）'],
  ['UTC', '协调世界时（UTC）'],
] as const;

const HOT_FREQ_OPTIONS = [
  ['300', '每 5 分钟'],
  ['600', '每 10 分钟'],
  ['1800', '每 30 分钟'],
  ['3600', '每 1 小时'],
] as const;

const HOT_RETENTION_OPTIONS = [
  ['30', '保留 30 天'],
  ['90', '保留 90 天'],
  ['180', '保留 180 天'],
  ['365', '保留 365 天'],
] as const;

function HotSettingsTab({
  hotState,
}: {
  hotState: NonNullable<SettingsWorkbenchProps['hotState']>;
}) {
  const baseConfig = (hotState.config && typeof hotState.config === 'object' ? hotState.config : {}) as Record<string, any>;
  const [draft, setDraft] = useState<Record<string, any>>(() => JSON.parse(JSON.stringify(baseConfig)));
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [rawJsonOpen, setRawJsonOpen] = useState(false);
  const [rawJsonText, setRawJsonText] = useState(() => JSON.stringify(baseConfig, null, 2));
  const [jsonError, setJsonError] = useState('');

  useEffect(() => {
    const next = hotState.config && typeof hotState.config === 'object' ? hotState.config : {};
    setDraft(JSON.parse(JSON.stringify(next)));
    setRawJsonText(JSON.stringify(next, null, 2));
    setJsonError('');
  }, [hotState.config]);

  const disabled = Boolean(hotState.busy || hotState.pending);
  const stateKey = String(hotState.status?.state || 'disabled');
  const statusBadge =
    stateKey === 'initialized'
      ? { label: '运行中', tone: 'live' as const }
      : stateKey === 'stopped'
        ? { label: '已停止', tone: 'warning' as const }
        : { label: '未初始化', tone: 'muted' as const };

  const collection = draft.collection || {};
  const worker = draft.worker || {};
  const database = draft.database || {};
  const budget = draft.budget || {};
  const model = draft.model || {};
  const retention = draft.retention || {};

  const isDirty = JSON.stringify(draft) !== JSON.stringify(baseConfig);
  const currentFreq = String(collection.frequencySeconds ?? 600);
  const freqOptions: ReadonlyArray<readonly [string, string]> = HOT_FREQ_OPTIONS.some(([v]) => v === currentFreq)
    ? HOT_FREQ_OPTIONS
    : [...HOT_FREQ_OPTIONS, [currentFreq, `每 ${Math.max(1, Math.round(Number(currentFreq) / 60))} 分钟`]];
  const currentRetention = String(retention.days ?? 365);
  const retentionOptions: ReadonlyArray<readonly [string, string]> = HOT_RETENTION_OPTIONS.some(
    ([v]) => v === currentRetention,
  )
    ? HOT_RETENTION_OPTIONS
    : [...HOT_RETENTION_OPTIONS, [currentRetention, `保留 ${currentRetention} 天`]];

  const patchDraft = (updater: (prev: Record<string, any>) => Record<string, any>) => {
    setDraft((prev) => {
      const next = updater(prev);
      setRawJsonText(JSON.stringify(next, null, 2));
      setJsonError('');
      return next;
    });
  };

  return (
    <form
      data-hot-workspace=""
      data-hot-form="configuration"
      data-hot-form-key="configuration"
      className="rwb-settings-stack"
    >
      <textarea
        name="configuration"
        aria-hidden="true"
        tabIndex={-1}
        className="rwb-sr-only"
        readOnly
        value={jsonError ? rawJsonText : JSON.stringify(draft, null, 2)}
      />

      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <h2 className="rwb-sp-group-title">热点事件后台引擎</h2>
          <div className="rwb-sp-chart-actions">
            {stateKey === 'initialized' ? (
              <a className="rwb-sp-btn" href="#/intel/hot">
                查看事件 ↗
              </a>
            ) : null}
            <RefreshButton
              size="sm"
              label="刷新状态"
              loadingLabel="刷新中…"
              loading={Boolean(hotState.loading)}
              disabled={Boolean(hotState.loading)}
              data-hot-action="refresh"
            />
            <button type="submit" className="rwb-sp-btn is-primary" disabled={disabled || !isDirty || Boolean(jsonError)}>
              保存配置
            </button>
          </div>
        </div>
        <div className="rwb-sp-card">
          {hotState.error ? (
            <div className="rwb-sp-substatus is-danger" role="alert">
              <span className="rwb-sp-dot is-danger" aria-hidden="true" />
              <span>{hotState.error}</span>
            </div>
          ) : null}
          {hotState.message ? (
            <div className="rwb-sp-substatus is-live" role="status">
              <span className="rwb-sp-dot is-live" aria-hidden="true" />
              <span>{hotState.message}</span>
            </div>
          ) : null}
          {hotState.pending ? (
            <div className="rwb-sp-substatus" role="status">
              <span className="rwb-sp-dot is-warning" aria-hidden="true" />
              <span>上次操作结果尚未确认，可点击重试原请求。</span>
              <button type="button" className="rwb-sp-btn" data-hot-action="retry" disabled={Boolean(hotState.busy)}>
                重试
              </button>
            </div>
          ) : null}

          <div className="rwb-sp-row">
            <div className="rwb-sp-ds-left">
              <span className={`rwb-sp-ds-avatar${statusBadge.tone === 'live' ? ' is-emerald' : ''}`} aria-hidden="true">
                <ShellIcon name="radar" className="rwb-sp-ds-svg-icon" />
              </span>
              <div className="rwb-sp-row-copy">
                <span className="rwb-sp-row-title">24 小时事件采集与归组</span>
                <span className="rwb-sp-row-desc">
                  {stateKey === 'disabled'
                    ? '关闭时仍可直接用数据源按需查新闻；首次启用需在终端执行 rwb hot setup。'
                    : '后台定时抓取并去重生成事件时间线与定期简报。'}
                </span>
              </div>
            </div>
            <div className="rwb-sp-channel-actions">
              <span className={`rwb-sp-status-pill is-${statusBadge.tone}`}>
                <span className={`rwb-sp-dot is-${statusBadge.tone}`} aria-hidden="true" />
                <span>{statusBadge.label}</span>
              </span>
              {stateKey === 'stopped' ? (
                <button type="button" className="rwb-sp-btn is-primary" data-hot-action="start" disabled={disabled}>
                  启动
                </button>
              ) : null}
              {stateKey === 'initialized' ? (
                <>
                  <button type="button" className="rwb-sp-btn" data-hot-action="restart" disabled={disabled}>
                    重启
                  </button>
                  <button type="button" className="rwb-sp-btn" data-hot-action="stop" disabled={disabled}>
                    停止
                  </button>
                </>
              ) : null}
            </div>
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">AI 模型研判</span>
              <span className="rwb-sp-row-desc">自动对归组事件评估研究重要性、相关性与信息增量。</span>
            </div>
            <div className="rwb-sp-row-control">
              <ToggleSwitch
                id="hot-model-toggle"
                label="AI 模型研判"
                checked={Boolean(model.enabled)}
                onChange={(e) =>
                  patchDraft((prev) => ({ ...prev, model: { ...(prev.model || {}), enabled: e.target.checked } }))
                }
              />
            </div>
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">采集频率</span>
              <span className="rwb-sp-row-desc">后台定时抓取新报道的时间间隔。</span>
            </div>
            <div className="rwb-sp-row-control">
              <SettingsSelect
                id="hot-freq-select"
                name="hot_freq_ui"
                label="采集频率"
                value={currentFreq}
                options={freqOptions}
                onChange={(val) =>
                  patchDraft((prev) => ({
                    ...prev,
                    collection: { ...(prev.collection || {}), frequencySeconds: Number(val) || 600 },
                  }))
                }
              />
            </div>
          </div>

          <div className="rwb-sp-row">
            <div className="rwb-sp-row-copy">
              <span className="rwb-sp-row-title">数据保留</span>
              <span className="rwb-sp-row-desc">历史事件与原始材料在本地数据库的保留期限。</span>
            </div>
            <div className="rwb-sp-row-control">
              <SettingsSelect
                id="hot-retention-select"
                name="hot_retention_ui"
                label="数据保留"
                value={currentRetention}
                options={retentionOptions}
                onChange={(val) =>
                  patchDraft((prev) => ({
                    ...prev,
                    retention: { ...(prev.retention || {}), days: Number(val) || 365 },
                  }))
                }
              />
            </div>
          </div>
        </div>
      </div>

      <div className="rwb-sp-group">
        <div className="rwb-sp-group-header">
          <h2 className="rwb-sp-group-title">高级参数</h2>
          <button
            type="button"
            className="rwb-sp-ds-group-toggle"
            aria-expanded={advancedOpen}
            onClick={() => setAdvancedOpen((prev) => !prev)}
          >
            <span>{advancedOpen ? '收起' : '展开'}</span>
            <ShellIcon name="chevronDown" className={`rwb-sp-collapsible-chevron${advancedOpen ? ' is-rotated' : ''}`} />
          </button>
        </div>
        <div className="rwb-sp-card">
          {advancedOpen ? (
              <>
                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <span className="rwb-sp-row-title">启用热点服务</span>
                    <span className="rwb-sp-row-desc">控制服务配置里的 enabled 标志，保存后重启生效。</span>
                  </div>
                  <div className="rwb-sp-row-control">
                    <ToggleSwitch
                      id="hot-enabled-toggle"
                      label="启用热点服务"
                      checked={Boolean(draft.enabled)}
                      onChange={(e) => patchDraft((prev) => ({ ...prev, enabled: e.target.checked }))}
                    />
                  </div>
                </div>

                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <span className="rwb-sp-row-title">显示时区</span>
                    <span className="rwb-sp-row-desc">事件时间线与冻结简报使用的默认时区。</span>
                  </div>
                  <div className="rwb-sp-row-control">
                    <SettingsSelect
                      id="hot-timezone-select"
                      name="hot_timezone_ui"
                      label="显示时区"
                      value={String(draft.timezone || 'Asia/Shanghai')}
                      options={HOT_TIMEZONE_OPTIONS}
                      onChange={(val) => patchDraft((prev) => ({ ...prev, timezone: val }))}
                    />
                  </div>
                </div>

                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <span className="rwb-sp-row-title">抓取上限与回溯天数</span>
                    <span className="rwb-sp-row-desc">单次最多抓取条数与首次回溯天数。</span>
                  </div>
                  <div className="rwb-sp-row-control rwb-sp-inline-pair">
                    <label className="rwb-sp-mini-num">
                      <span>上限</span>
                      <input
                        type="number"
                        min={10}
                        max={5000}
                        value={Number(collection.maxItems ?? 200)}
                        onChange={(e) =>
                          patchDraft((prev) => ({
                            ...prev,
                            collection: { ...(prev.collection || {}), maxItems: Math.max(1, Number(e.target.value) || 1) },
                          }))
                        }
                      />
                    </label>
                    <label className="rwb-sp-mini-num">
                      <span>回溯</span>
                      <input
                        type="number"
                        min={1}
                        max={365}
                        value={Number(collection.backfillDays ?? 30)}
                        onChange={(e) =>
                          patchDraft((prev) => ({
                            ...prev,
                            collection: { ...(prev.collection || {}), backfillDays: Math.max(1, Number(e.target.value) || 1) },
                          }))
                        }
                      />
                    </label>
                  </div>
                </div>

                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <span className="rwb-sp-row-title">数据库主机与端口</span>
                    <span className="rwb-sp-row-desc">专用 PostgreSQL 实例地址（密码存系统凭据库）。</span>
                  </div>
                  <div className="rwb-sp-row-control rwb-sp-inline-pair">
                    <input
                      className="rwb-sp-compact-input"
                      value={String(database.host || '127.0.0.1')}
                      placeholder="127.0.0.1"
                      onChange={(e) =>
                        patchDraft((prev) => ({ ...prev, database: { ...(prev.database || {}), host: e.target.value } }))
                      }
                    />
                    <input
                      type="number"
                      className="rwb-sp-compact-input is-port"
                      value={Number(database.port ?? 55432)}
                      onChange={(e) =>
                        patchDraft((prev) => ({
                          ...prev,
                          database: { ...(prev.database || {}), port: Number(e.target.value) || 55432 },
                        }))
                      }
                    />
                  </div>
                </div>

                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <span className="rwb-sp-row-title">专用数据库名</span>
                    <span className="rwb-sp-row-desc">隔离存储热点事件与原文材料的 PostgreSQL 库名。</span>
                  </div>
                  <div className="rwb-sp-row-control">
                    <input
                      className="rwb-sp-compact-input"
                      value={String(database.name || 'rwb_hot')}
                      placeholder="rwb_hot"
                      onChange={(e) =>
                        patchDraft((prev) => ({ ...prev, database: { ...(prev.database || {}), name: e.target.value } }))
                      }
                    />
                  </div>
                </div>

                <div className="rwb-sp-row">
                  <div className="rwb-sp-row-copy">
                    <span className="rwb-sp-row-title">并发、重试与每日预算</span>
                    <span className="rwb-sp-row-desc">预算设为 0 表示不限制。</span>
                  </div>
                  <div className="rwb-sp-row-control rwb-sp-inline-pair">
                    <label className="rwb-sp-mini-num">
                      <span>并发</span>
                      <input
                        type="number"
                        min={1}
                        max={16}
                        value={Number(worker.concurrency ?? 2)}
                        onChange={(e) =>
                          patchDraft((prev) => ({
                            ...prev,
                            worker: { ...(prev.worker || {}), concurrency: Math.max(1, Number(e.target.value) || 1) },
                          }))
                        }
                      />
                    </label>
                    <label className="rwb-sp-mini-num">
                      <span>重试</span>
                      <input
                        type="number"
                        min={0}
                        max={10}
                        value={Number(worker.maxRetries ?? 3)}
                        onChange={(e) =>
                          patchDraft((prev) => ({
                            ...prev,
                            worker: { ...(prev.worker || {}), maxRetries: Math.max(0, Number(e.target.value) || 0) },
                          }))
                        }
                      />
                    </label>
                    <label className="rwb-sp-mini-num">
                      <span>日预算</span>
                      <input
                        type="number"
                        min={0}
                        value={Number(budget.maxCallsPerDay ?? 0)}
                        onChange={(e) =>
                          patchDraft((prev) => ({
                            ...prev,
                            budget: { ...(prev.budget || {}), maxCallsPerDay: Math.max(0, Number(e.target.value) || 0) },
                          }))
                        }
                      />
                    </label>
                  </div>
                </div>

                <div className={`rwb-sp-ds-item${rawJsonOpen ? ' is-open' : ''}`}>
                  <button
                    type="button"
                    className="rwb-sp-row rwb-sp-ds-row"
                    aria-expanded={rawJsonOpen}
                    onClick={() => setRawJsonOpen((prev) => !prev)}
                  >
                    <div className="rwb-sp-row-copy">
                      <span className="rwb-sp-row-title">原始 JSON 配置</span>
                      <span className="rwb-sp-row-desc">仅调试底层字段时使用。</span>
                    </div>
                    <ShellIcon
                      name="chevronDown"
                      className={`rwb-sp-collapsible-chevron${rawJsonOpen ? ' is-rotated' : ''}`}
                    />
                  </button>
                  {rawJsonOpen ? (
                    <div className="rwb-sp-subpanel">
                      <div className="rwb-sp-chip-row">
                        <textarea
                          rows={8}
                          spellCheck={false}
                          className="rwb-sp-json-editor"
                          value={rawJsonText}
                          onChange={(e) => {
                            const nextText = e.target.value;
                            setRawJsonText(nextText);
                            try {
                              const parsed = JSON.parse(nextText);
                              if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
                                setDraft(parsed);
                                setJsonError('');
                              } else {
                                setJsonError('JSON 根必须是对象');
                              }
                            } catch {
                              setJsonError('JSON 格式有误，请修正后再保存');
                            }
                          }}
                        />
                        {jsonError ? <span className="rwb-sp-field-error">{jsonError}</span> : null}
                      </div>
                    </div>
                  ) : null}
                </div>
              </>
            ) : (
              <button
                type="button"
                className="rwb-sp-ds-public-summary"
                aria-expanded={false}
                onClick={() => setAdvancedOpen(true)}
              >
                <span>
                  时区 {draft.timezone || 'Asia/Shanghai'} · PostgreSQL {database.host || '127.0.0.1'}:{database.port ?? 55432} · 并发 {worker.concurrency ?? 2} · 原始 JSON
                </span>
              </button>
            )}
          </div>
        </div>
    </form>
  );
}

export function SettingsWorkbench({
  section,
  sections,
  account,
  busy,
  appearanceFields,
  appearanceSync,
  onUpdateAppearance,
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
  tabbit,
  tabbitError,
  tabbitErrorCode,
  tabbitErrorStatus,
  localCategory,
  localIntegrations,
  localVerificationTarget,
  onToggleOfficeAutoConsent,
  connections,
  selectedConnectionId,
  connectionDetailOpen,
  selectedConnectionConfiguration,
  onSaveConnectionSilent,
  onRemoveConnection,
  hotState,
  discoveryTracking,
  onRefreshDiscoveryTracking,
  onControlDiscoveryTracking,
  deliveryChannels,
  onSaveDeliveryChannel,
  onDeleteDeliveryChannel,
  onTestDeliveryChannel,
  chartPreferences,
  onSaveChartPreferences,
  operationsProps,
  progressProps,
}: SettingsWorkbenchProps) {
  const visibleSections = sections.filter(
    (item) => item.id !== 'docs' && (!item.accountOnly || account?.id) && (!item.adminOnly || account?.role === 'admin'),
  );
  const normalizedSection = section === 'docs' ? 'general' : section;
  const isAccountSection = normalizedSection === 'account' && Boolean(account);
  const activeMeta = isAccountSection
    ? { id: 'account', label: '账号', description: '', refreshable: false }
    : visibleSections.find((item) => item.id === normalizedSection) || visibleSections[0];
  const activeId = activeMeta?.id || 'general';
  const showTabbit = !localCategory || ['all', 'browsers'].includes(localCategory);

  const [navFilter, setNavFilter] = useState('');
  const [railAccountOpen, setRailAccountOpen] = useState(false);
  const [railSigningOut, setRailSigningOut] = useState(false);
  const railAccountRef = useRef<HTMLDivElement | null>(null);
  const navSearchRef = useRef<HTMLInputElement | null>(null);
  const scrollContainerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (scrollContainerRef.current) {
      scrollContainerRef.current.scrollTop = 0;
    }
    setRailAccountOpen(false);
  }, [activeId]);

  useEffect(() => {
    if (!railAccountOpen) return;
    const onPointerDown = (event: MouseEvent) => {
      if (railAccountRef.current && !railAccountRef.current.contains(event.target as Node)) {
        setRailAccountOpen(false);
      }
    };
    document.addEventListener('mousedown', onPointerDown);
    return () => document.removeEventListener('mousedown', onPointerDown);
  }, [railAccountOpen]);

  const [railLogoutError, setRailLogoutError] = useState('');
  const [adminBridgeSetupOpen, setAdminBridgeSetupOpen] = useState(false);

  const handleRailLogout = async () => {
    if (railSigningOut) return;
    setRailSigningOut(true);
    setRailLogoutError('');
    try {
      const basePath = (globalThis as { __RWB_BASE_PATH__?: string }).__RWB_BASE_PATH__ || '';
      const res = await fetch(`${basePath}/api/server/logout`, {
        method: 'POST',
        credentials: 'same-origin',
      });
      if (!res.ok && res.status !== 401) throw new Error('退出登录失败，请重试。');
      try {
        sessionStorage.removeItem('rwb.bridge-landing.v1');
      } catch {
        // Ignore storage restrictions.
      }
      globalThis.location?.assign?.(`${basePath}/auth`);
    } catch (err) {
      setRailLogoutError(err instanceof Error ? err.message : '退出登录失败，请重试。');
      setRailSigningOut(false);
    }
  };

  const [modalClosing, setModalClosing] = useState(false);
  const closeModalTimerRef = useRef<number | null>(null);

  useEffect(() => () => {
    if (closeModalTimerRef.current !== null) window.clearTimeout(closeModalTimerRef.current);
  }, []);

  const closeSettingsModal = () => {
    if (!globalThis.location || modalClosing) return;
    let returnHash = '#/market';
    try {
      const saved = globalThis.sessionStorage?.getItem('rwb.last_non_settings_hash') || '';
      if (saved && saved.startsWith('#/') && !/^#\/(settings|account)(\/|\?|$)/.test(saved)) {
        returnHash = saved;
      }
    } catch {
      /* ignore storage errors */
    }
    if (
      typeof window === 'undefined' ||
      window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches ||
      document.documentElement?.dataset?.motion === 'reduced'
    ) {
      globalThis.location.hash = returnHash;
      return;
    }
    setModalClosing(true);
    closeModalTimerRef.current = window.setTimeout(() => {
      closeModalTimerRef.current = null;
      globalThis.location.hash = returnHash;
    }, 170);
  };

  const [subpage, setSubpageState] = useState<{ label: string; onBack: () => void } | null>(null);
  const subpageRef = useRef<{ label: string; onBack: () => void } | null>(null);
  const handleSubpageChange = useCallback((next: { label: string; onBack: () => void } | null) => {
    subpageRef.current = next;
    setSubpageState(next);
    if (scrollContainerRef.current) {
      scrollContainerRef.current.scrollTop = 0;
    }
  }, []);

  useEffect(() => {
    subpageRef.current = null;
    setSubpageState(null);
  }, [activeId]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        if (subpageRef.current) {
          event.preventDefault();
          subpageRef.current.onBack();
          return;
        }
        closeSettingsModal();
        return;
      }
      if (event.key === '/' && !event.metaKey && !event.ctrlKey && !event.altKey) {
        const target = event.target as HTMLElement | null;
        if (
          target &&
          (target.tagName === 'INPUT' ||
            target.tagName === 'TEXTAREA' ||
            target.tagName === 'SELECT' ||
            target.isContentEditable)
        ) {
          return;
        }
        event.preventDefault();
        navSearchRef.current?.focus();
      }
    };
    globalThis.addEventListener?.('keydown', onKeyDown);
    return () => globalThis.removeEventListener?.('keydown', onKeyDown);
  }, []);

  useEffect(() => {
    prefetchModelProfiles();
  }, []);

  const SETTINGS_SEARCH_KEYWORDS: Record<string, string> = {
    general: '默认首页 应用内通知 删除前确认 工作台 偏好 授权 home notice',
    appearance: '主题 浅色 深色 暗黑 跟随系统 预设 玫瑰 鸢尾 森林 海洋 暖橙 磨砂 玻璃 透明度 对比度 字体 等宽数字 涨跌配色 红涨绿跌 theme dark light font contrast',
    chart: 'k线 图表 副图 技术指标 macd kdj rsi boll ma ema wr cci atr obv 筹码分布 方案 预设 candle indicator chip',
    system: '业务影响 受影响任务 故障 责任人 跟踪 交付 system',
    users: '用户 账号 成员 权限 令牌 邮箱 批量 导入 强退 删除 租户 users',
    security: '安全 审计 封禁 ip 解封 锁定 登录 失败 限流 扫描 调用 排行 audit security',
    data: '数据源 wind 万得 天软 tinysoft 同花顺 ifind 华安 国金 道乐 tikhub 中金 中国证券网 上海证券报 cnstock 公开来源 akshare 东财 新浪 腾讯 宏观 央行 行情 基金 商品 api key',
    knowledge: '知识库 weknora 研报 同步目录 入库 数据仓 postgresql pg mysql 数据库 warehouse',
    channels: '通知 渠道 飞书 企微 企业微信 钉钉 邮件 email webhook 推送 feishu wecom dingtalk',
    local: '本机 应用 excel word powerpoint ppt office chrome edge tabbit 浏览器 自动化 wps obsidian notion bloomberg 富途',
    hot: '热点 事件 新闻 采集 后台 引擎 ai研判 频率 保留 时区',
    model: '模型 服务商 deepseek openai gpt minimax 阿里云 api key llm',
    operations: '运行 用量 服务状态 健康 端口 web 8088 datahub 快照 缓存 本地存储 磁盘 日志',
    agents: '外部 Agent agent harness mcp codex claude cursor antigravity 接入 探测 webhook',
    plugins: '插件 沙箱 zip 扩展 权限 审批 指纹 plugin sandbox',
    progress: '研发 进展 里程碑 更新日志 changelog 版本',
    docs: '项目文档 文档中心 架构 api 接口 技能目录 paperclip docs',
  };

  const navItems: Array<{
    id: string;
    label: string;
    href: string;
    group: string;
    icon: string;
    active: boolean;
    external?: boolean;
  }> = [
    ...visibleSections.map((item) => ({
      id: item.id,
      label: item.label,
      href: `#/settings/${item.id}`,
      group: item.group || '',
      icon: item.icon || 'settings',
      active: item.id === activeId,
    })),
    {
      id: 'docs',
      label: '项目文档',
      href: `${((globalThis as { __RWB_BASE_PATH__?: string }).__RWB_BASE_PATH__ || '')}/api/research/documentation/index.html`,
      group: '项目',
      icon: 'document',
      active: false,
      external: true,
    },
  ];

  const query = navFilter.trim().toLowerCase();
  const filteredNavItems = query
    ? navItems.filter((item) => {
        const keywords = SETTINGS_SEARCH_KEYWORDS[item.id] || '';
        return (
          item.label.toLowerCase().includes(query) ||
          item.group.toLowerCase().includes(query) ||
          keywords.toLowerCase().includes(query)
        );
      })
    : navItems;

  const groupedNav: Array<{ group: string; items: typeof navItems }> = [];
  for (const item of filteredNavItems) {
    const last = groupedNav[groupedNav.length - 1];
    if (last && last.group === item.group) {
      last.items.push(item);
    } else {
      groupedNav.push({ group: item.group, items: [item] });
    }
  }

  return (
    <div
      className={`settings-layout rwb-settings-modal-backdrop${modalClosing ? ' is-closing' : ''}`}
      data-settings-modal-backdrop=""
      onClick={(event) => {
        if (event.target === event.currentTarget) closeSettingsModal();
      }}
    >
      <div
        className={`rwb-settings-modal${modalClosing ? ' is-closing' : ''}`}
        role="dialog"
        aria-modal="true"
        aria-label="设置"
        data-settings-modal=""
      >
        <aside className="rwb-settings-modal-rail">
          <label className="rwb-settings-modal-search">
            <ShellIcon name="search" />
            <input
              ref={navSearchRef}
              type="search"
              value={navFilter}
              placeholder="搜索"
              aria-label="搜索设置项"
              data-settings-sidebar-search=""
              onChange={(e) => setNavFilter(e.currentTarget.value)}
            />
            <kbd className="rwb-settings-sidebar-kbd" aria-hidden="true">/</kbd>
          </label>

          <nav className="settings-navigation rwb-settings-modal-nav" aria-label="设置分类">
            {groupedNav.length > 0 ? (
              groupedNav.map((grp) => (
                <div key={grp.group || '__top__'} className="rwb-settings-sidebar-group">
                  {grp.group ? (
                    <span className="rwb-settings-sidebar-group-title">{grp.group}</span>
                  ) : null}
                  {grp.items.map((item) => {
                    const iconName = hasShellIcon(item.icon) ? item.icon : 'settings';
                    return (
                      <a
                        key={item.id}
                        href={item.href}
                        target={item.external ? '_blank' : undefined}
                        rel={item.external ? 'noopener noreferrer' : undefined}
                        className={`settings-navigation-link rwb-settings-modal-nav-link ${item.active ? 'active' : ''}`.trim()}
                        aria-current={item.active ? 'page' : undefined}
                        data-settings-project-docs={item.id === 'docs' ? '' : undefined}
                      >
                        <ShellIcon name={iconName} />
                        <span>{item.label}</span>
                        {item.external ? (
                          <span className="rwb-sp-nav-ext" aria-hidden="true">↗</span>
                        ) : null}
                      </a>
                    );
                  })}
                </div>
              ))
            ) : (
              <p className="small muted">未找到匹配的设置项</p>
            )}
          </nav>

          {account ? (
            <div className="rwb-settings-modal-rail-footer" ref={railAccountRef}>
              {railAccountOpen ? (
                <div className="rwb-sp-rail-account-popover" role="menu" aria-label="账号菜单">
                  <div className="rwb-sp-rail-popover-header">
                    <span className="rwb-sp-rail-avatar-circle" aria-hidden="true">
                      {Array.from(String(account.username || 'A'))[0]?.toLocaleUpperCase() || 'A'}
                    </span>
                    <div className="rwb-sp-rail-popover-meta">
                      <strong>{account.username}</strong>
                      <small>{account.role === 'admin' ? '管理员' : '普通用户'}</small>
                    </div>
                  </div>
                  <div className="rwb-sp-rail-popover-divider" />
                  <button
                    type="button"
                    role="menuitem"
                    className="rwb-sp-rail-popover-item"
                    onClick={() => {
                      setRailAccountOpen(false);
                      if (globalThis.location) {
                        globalThis.location.hash = '#/account';
                      }
                    }}
                  >
                    <ShellIcon name="user" />
                    <span>管理账号</span>
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    className="rwb-sp-rail-popover-item is-danger"
                    disabled={railSigningOut}
                    onClick={() => void handleRailLogout()}
                  >
                    <ShellIcon name="logout" />
                    <span>{railSigningOut ? '退出中…' : '退出登录'}</span>
                  </button>
                  {railLogoutError ? (
                    <p className="rwb-sp-rail-popover-error" role="alert">
                      {railLogoutError}
                    </p>
                  ) : null}
                </div>
              ) : null}
              <button
                type="button"
                className={`rwb-sp-rail-avatar-btn ${activeId === 'account' || railAccountOpen ? 'is-active' : ''}`.trim()}
                aria-label={`账号菜单：${account.username}`}
                aria-expanded={railAccountOpen}
                aria-haspopup="menu"
                onClick={() => {
                  setRailLogoutError('');
                  setRailAccountOpen((prev) => !prev);
                }}
              >
                {Array.from(String(account.username || 'A'))[0]?.toLocaleUpperCase() || 'A'}
              </button>
            </div>
          ) : null}
        </aside>

        <section className="settings-page rwb-settings-modal-main" data-settings-section={activeId}>
          <header className="settings-page-header rwb-sp-settings-topbar">
            <div className="rwb-sp-breadcrumb" aria-label="设置位置">
              {subpage ? (
                <>
                  <button
                    type="button"
                    className="rwb-sp-breadcrumb-back"
                    onClick={subpage.onBack}
                  >
                    <ShellIcon name="chevronLeft" className="ui-icon" />
                    <span>{activeMeta?.label || '通用'}</span>
                  </button>
                  <span aria-hidden="true">/</span>
                  <strong>{subpage.label}</strong>
                </>
              ) : (
                <>
                  <span>设置</span>
                  <span aria-hidden="true">/</span>
                  <strong>{activeMeta?.label || '通用'}</strong>
                </>
              )}
            </div>
            <div className="rwb-sp-topbar-actions">
              {activeMeta?.refreshable &&
              !['data', 'channels', 'local', 'model'].includes(activeMeta.id) ? (
                <RefreshButton size="sm" label="刷新状态" loading={Boolean(busy)} disabled={busy} data-refresh="" />
              ) : null}
              <button
                type="button"
                className="rwb-sp-close-btn"
                data-settings-close=""
                aria-label="关闭设置"
                title="关闭设置 (Esc)"
                onClick={closeSettingsModal}
              >
                <ShellIcon name="close" />
              </button>
            </div>
          </header>

          <div className="rwb-sp-settings-scroll" ref={scrollContainerRef}>
            <div className="rwb-sp-settings-content">
              {activeMeta?.description && !['appearance', 'general', 'account', 'users', 'security', 'data', 'knowledge', 'channels', 'chart', 'local', 'hot', 'model', 'operations', 'agents', 'plugins', 'progress', 'legacy'].includes(activeId) ? (
                <p className="rwb-sp-section-intro">{activeMeta.description}</p>
              ) : null}

              {activeId === 'general' ? (
                <GeneralSettingsTab
                  account={account}
                  discoveryTracking={discoveryTracking}
                  onRefreshDiscoveryTracking={onRefreshDiscoveryTracking}
                  onControlDiscoveryTracking={onControlDiscoveryTracking}
                  runtime={runtime}
                  runtimeRefreshedAt={runtimeRefreshedAt}
                  runtimeRefreshPending={runtimeRefreshPending}
                  runtimeRefreshError={runtimeRefreshError}
                  runtimeRefreshErrorCode={runtimeRefreshErrorCode}
                  runtimeRefreshErrorStatus={runtimeRefreshErrorStatus}
                  onRefreshRuntime={onRefreshRuntime}
                />
              ) : null}

              {activeId === 'appearance' ? (
                <AppearanceSettingsTab
                  appearanceFields={appearanceFields}
                  appearanceSync={appearanceSync}
                  onUpdateAppearance={onUpdateAppearance}
                />
              ) : null}

              {activeId === 'account' && account ? (
                <AccountSettingsTab account={account} />
              ) : null}

              {activeId === 'system' && account?.id ? (
                <SystemWorkspace userId={account.id} admin={account.role === 'admin'} />
              ) : null}

              {activeId === 'users' ? (
                <div
                  data-account-management-slot=""
                  data-rwb-react-users="true"
                  className="rwb-island-host"
                >
                  <UsersManagementTab currentAccount={account} />
                </div>
              ) : null}

              {activeId === 'security' ? (
                <SecurityAuditTab currentAccount={account} />
              ) : null}

              {activeId === 'model' ? (
                <ModelSettingsTab
                  account={account}
                  runtime={runtime}
                  runtimeLabel={runtimeLabel}
                  runtimeError={runtimeError}
                  runtimeErrorCode={runtimeErrorCode}
                  runtimeErrorStatus={runtimeErrorStatus}
                  runtimeRefreshedAt={runtimeRefreshedAt}
                  runtimeRefreshPending={runtimeRefreshPending}
                  runtimeRefreshError={runtimeRefreshError}
                  runtimeRefreshErrorCode={runtimeRefreshErrorCode}
                  runtimeRefreshErrorStatus={runtimeRefreshErrorStatus}
                  onRefreshRuntime={onRefreshRuntime}
                  onSubpageChange={handleSubpageChange}
                  busy={busy}
                />
              ) : null}

              {activeId === 'data' ? (
                <div className="rwb-settings-stack" data-settings-data-group="">
                  <DataHubCenterWorkspace
                    initialModule="sources"
                    account={account}
                    connectionsSources={connections?.sources}
                    sourcesContent={
                      account && !account.primary ? (
                        <UnifiedBridgeDataSourcesView
                          key={account.username || 'tenant'}
                          mcpEnabled={account.mcp_readonly_enabled !== false}
                        />
                      ) : connections?.sources ? (
                        <DataSourcesSettingsTab
                          connections={connections}
                          selectedConnectionId={selectedConnectionId}
                          connectionDetailOpen={connectionDetailOpen}
                          selectedConnectionConfiguration={selectedConnectionConfiguration}
                          busy={busy}
                          onSaveConnectionSilent={onSaveConnectionSilent}
                          onRemoveConnection={onRemoveConnection}
                          topSlot={
                            account ? (
                              <LocalBridgeStatusBar
                                key={account.username || 'admin'}
                                required={false}
                                mcpEnabled={account.mcp_readonly_enabled !== false}
                                setupOpen={adminBridgeSetupOpen}
                                onSetupOpenChange={setAdminBridgeSetupOpen}
                              />
                            ) : undefined
                          }
                        />
                      ) : (
                        <StateView variant="loading" layout="cards" title="正在读取数据源连接…" />
                      )
                    }
                  />
                </div>
              ) : null}

              {activeId === 'knowledge' ? (
                <KnowledgeAndStorageTab
                  connections={connections}
                  selectedConnectionId={selectedConnectionId}
                  connectionDetailOpen={connectionDetailOpen}
                  selectedConnectionConfiguration={selectedConnectionConfiguration}
                  busy={busy}
                  onSaveConnectionSilent={onSaveConnectionSilent}
                  onRemoveConnection={onRemoveConnection}
                  showLocalBridgeReports={Boolean(account)}
                />
              ) : null}

              {activeId === 'local' ? (
                localIntegrations ? (
                  <LocalIntegrationsTab
                    localIntegrations={localIntegrations}
                    localVerificationTarget={localVerificationTarget}
                    onToggleOfficeAutoConsent={onToggleOfficeAutoConsent}
                    tabbit={tabbit}
                    tabbitError={tabbitError}
                    tabbitErrorCode={tabbitErrorCode}
                    tabbitErrorStatus={tabbitErrorStatus}
                    busy={busy}
                  />
                ) : (
                  <div className="rwb-settings-stack">
                    <StateView variant="loading" layout="cards" title="正在读取本机应用诊断…" />
                    {showTabbit ? (
                      <TabbitCliCard
                        tabbit={tabbit}
                        error={tabbitError}
                        errorCode={tabbitErrorCode}
                        errorStatus={tabbitErrorStatus}
                        busy={busy}
                      />
                    ) : null}
                  </div>
                )
              ) : null}

              {activeId === 'chart' ? (
                <div className="rwb-sp-group" data-settings-chart-group="">
                  <ChartPreferencesTab
                    chartPreferences={chartPreferences}
                    onSaveChartPreferences={onSaveChartPreferences}
                  />
                </div>
              ) : null}

              {activeId === 'channels' ? (
                <div className="rwb-sp-group" data-settings-channels-group="">
                  <NotificationChannelsTab
                    deliveryChannels={deliveryChannels}
                    onSaveDeliveryChannel={onSaveDeliveryChannel}
                    onDeleteDeliveryChannel={onDeleteDeliveryChannel}
                    onTestDeliveryChannel={onTestDeliveryChannel}
                  />
                </div>
              ) : null}

              {activeId === 'hot' ? (
                hotState ? (
                  <HotSettingsTab hotState={hotState} />
                ) : (
                  <StateView variant="loading" layout="cards" title="正在读取热点服务配置…" />
                )
              ) : null}

              {activeId === 'operations' ? (
                operationsProps ? (
                  <OperationsWorkspace {...operationsProps} />
                ) : (
                  <StateView variant="loading" layout="cards" title="正在读取运行与用量…" />
                )
              ) : null}

              {activeId === 'agents' ? (
                <div className="rwb-settings-stack" data-settings-agents-group="">
                  <ExternalHarnessesSettings
                    api="/api/research"
                    fallback={
                      <div className="rwb-sp-group">
                        <ExternalAgentsManager api="/api/research" />
                      </div>
                    }
                  />
                </div>
              ) : null}

              {activeId === 'plugins' ? (
                <div className="rwb-sp-plugins-host" data-settings-plugins-group="">
                  <PluginsSettingsTab currentAccount={account} />
                </div>
              ) : null}

              {activeId === 'progress' ? (
                progressProps ? (
                  <ProgressWorkspace {...progressProps} />
                ) : (
                  <StateView variant="loading" layout="feed" title="正在读取研发进展…" />
                )
              ) : null}

              {activeId === 'legacy' ? (
                <div className="rwb-settings-stack" data-settings-legacy-archive="">
                  <StatusBanner tone="info">
                    以下旧版模块已退出主导航与日常研究流程，现役研究统一由右下角 Harness Agent 承载；旧页面与历史数据仍完整保留，仅作归档回看。
                  </StatusBanner>

                  <div className="rwb-sp-group">
                    <div className="rwb-sp-group-header">
                      <h2 className="rwb-sp-group-title">旧版对话与协作工作台</h2>
                    </div>
                    <div className="rwb-sp-card">
                      {[
                        {
                          title: 'FinGPT 机构投研对话',
                          desc: '已退出主流程的旧版单会话投研对话页面，保留历史对话回看。',
                          href: '#/fingpt',
                        },
                        {
                          title: 'Claw 协作会话',
                          desc: '已退出主流程的旧版多步任务协作工作区，保留历史执行记录。',
                          href: '#/claw',
                        },
                        {
                          title: 'Claw 项目空间',
                          desc: '保留历史 Claw 项目分组、会话归档与跨会话文件引用。',
                          href: '#/claw?view=projects',
                        },
                        {
                          title: '会话回收站',
                          desc: '恢复已删除的 FinGPT 与 Claw 会话。',
                          href: '#/history?view=deleted',
                        },
                      ].map((entry) => (
                        <div className="rwb-sp-row" key={entry.href}>
                          <div className="rwb-sp-row-copy">
                            <span className="rwb-sp-row-title">{entry.title}</span>
                            <span className="rwb-sp-row-desc">{entry.desc}</span>
                          </div>
                          <div className="rwb-sp-row-control">
                            <a className="rwb-button" href={entry.href}>
                              打开归档
                            </a>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>

                  <div className="rwb-sp-group">
                    <div className="rwb-sp-group-header">
                      <h2 className="rwb-sp-group-title">旧版情报与热点研究</h2>
                    </div>
                    <div className="rwb-sp-card">
                      {[
                        {
                          title: '旧版热点洞察',
                          desc: '原情报二级导航中的热点洞察与本地 Hot 事件工作区；精华已拆入实时资讯（AI 日报/当前高热）、逻辑主线图谱与策略轮动，保留历史路由与数据回看。',
                          href: '#/intel/hot',
                        },
                        {
                          title: '旧版机会与风险',
                          desc: '原情报模块下的机会与风险信号/档案视图，已统一收编至「逻辑 → 标的库」，保留兼容直达。',
                          href: '#/intel/signals',
                        },
                      ].map((entry) => (
                        <div className="rwb-sp-row" key={entry.href}>
                          <div className="rwb-sp-row-copy">
                            <span className="rwb-sp-row-title">{entry.title}</span>
                            <span className="rwb-sp-row-desc">{entry.desc}</span>
                          </div>
                          <div className="rwb-sp-row-control">
                            <a className="rwb-button" href={entry.href}>
                              打开归档
                            </a>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>

                  <div className="rwb-sp-group">
                    <div className="rwb-sp-group-header">
                      <h2 className="rwb-sp-group-title">旧版策略与实验研究</h2>
                    </div>
                    <div className="rwb-sp-card">
                      {[
                        {
                          title: '旧版 ETF 模拟（工程 JSON）',
                          desc: '仅接受手工上传工程验证 JSON 的旧版 ETF 纸面模拟工具，保留历史运行回看。',
                          href: '#/simulation/etf-legacy',
                        },
                        {
                          title: '旧版策略验证（卖点规则 ZIP）',
                          desc: '仅支持手工上传行情 ZIP 的 4 条短线卖出规则对照检验工作台。',
                          href: '#/simulation/strategies',
                        },
                        {
                          title: '事件与日历研究',
                          desc: '基于历史冻结批次统计 9 大指数事件窗口收益与胜率分布的旧版实验台。',
                          href: '#/simulation/events',
                        },
                        {
                          title: '六维评分（历史实验）',
                          desc: '基于 9 大指数六轴打分与事件修正的历史评分实验，已被宏观与配置及框架轮动替代。',
                          href: '#/simulation/scores',
                        },
                      ].map((entry) => (
                        <div className="rwb-sp-row" key={entry.href}>
                          <div className="rwb-sp-row-copy">
                            <span className="rwb-sp-row-title">{entry.title}</span>
                            <span className="rwb-sp-row-desc">{entry.desc}</span>
                          </div>
                          <div className="rwb-sp-row-control">
                            <a className="rwb-button" href={entry.href}>
                              打开归档
                            </a>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>

                  <div className="rwb-sp-group">
                    <div className="rwb-sp-group-header">
                      <h2 className="rwb-sp-group-title">旧版自动化与研究机器人</h2>
                    </div>
                    <div className="rwb-sp-card">
                      {[
                        {
                          title: '旧版定时计划（Automations）',
                          desc: '保留历史版本锁定的定时任务定义与运行记录。',
                          href: '#/automations',
                        },
                        {
                          title: '旧版研究机器人（Research Bots）',
                          desc: '保留历史机器人配置与运行状态回看。',
                          href: '#/research-bots',
                        },
                      ].map((entry) => (
                        <div className="rwb-sp-row" key={entry.href}>
                          <div className="rwb-sp-row-copy">
                            <span className="rwb-sp-row-title">{entry.title}</span>
                            <span className="rwb-sp-row-desc">{entry.desc}</span>
                          </div>
                          <div className="rwb-sp-row-control">
                            <a className="rwb-button" href={entry.href}>
                              打开归档
                            </a>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              ) : null}
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
