import type {
  AccountGovernancePermissions,
  OperationsWorkspaceProps,
  ProgressWorkspaceProps,
} from '../workspace-types';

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

