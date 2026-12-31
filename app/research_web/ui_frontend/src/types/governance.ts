export interface AccountGovernancePermissions {
  allow_mcp_harness: boolean;
  allow_custom_models: boolean;
  expires_at: number | null;
}

export interface ServerUserDataBridge {
  online: boolean;
  connected?: boolean;
  device_count?: number;
  platform?: string | null;
  sources_count: number;
  sources?: string[];
  reports_mounted?: boolean;
  reports_root_name?: string | null;
}

export interface ServerUserItem {
  id: string;
  username: string;
  email?: string | null;
  role: 'admin' | 'user' | string;
  enabled: boolean;
  primary?: boolean;
  active_sessions?: number;
  mcp_tokens_count?: number;
  last_active_at?: number | null;
  runtime_status?: 'running' | 'hibernated' | 'stopped' | string;
  data_bridge?: ServerUserDataBridge | null;
  storage_bytes?: number;
  quota_bytes?: number;
  quota_status?: 'normal' | 'warning' | 'exceeded' | string;
  allow_mcp_harness?: boolean;
  allow_custom_models?: boolean;
  expires_at?: number | null;
  user_group?: string | null;
  must_change_password?: boolean;
}

export interface TeamWatchlistSymbolItem {
  symbol: string;
  name?: string;
  note?: string;
}

export interface TeamWatchlistPoolItem {
  id: string;
  name: string;
  description?: string;
  target_groups?: string[];
  symbols: TeamWatchlistSymbolItem[];
  created_by?: string;
  created_at?: number;
  updated_at?: number;
}

export interface ServerUserPoolSummary {
  running_count: number;
  hibernated_count?: number;
  max_instances: number;
  primary_resident?: boolean;
  additional_max_instances?: number;
  bridge_online_count: number;
}

export interface ServerUsersResponse {
  items: ServerUserItem[];
  primary_user_id: string | null;
  pool?: ServerUserPoolSummary | null;
}

export interface ServerMCPTokenItem {
  id: string;
  label: string;
  token_prefix: string;
  created_at: number | string;
  expires_at?: number | string | null;
  last_used_at?: number | string | null;
  last_client_hint?: string | null;
  revoked: boolean;
}

export interface ServerBatchCreateCreatedItem {
  id: string;
  username: string;
  email?: string | null;
  role: string;
  temporary_password?: string;
}

export interface ServerBatchCreateErrorItem {
  line?: number;
  username?: string;
  error: string;
}

export interface ServerBatchCreateResponse {
  created: ServerBatchCreateCreatedItem[];
  errors: ServerBatchCreateErrorItem[];
}

export interface SecurityOverviewSummary {
  active_bans_count: number;
  locked_accounts_count: number;
  recent_failures_24h: number;
  rate_limits_24h: number;
  scanner_blocks_24h: number;
}

export interface SecurityActiveBanItem {
  ip: string;
  reason: string;
  remaining_seconds: number;
  expires_at?: number | null;
}

export interface SecurityLockedAccountItem {
  username: string;
  failures: number;
  remaining_seconds: number;
  expires_at?: number | null;
}

export interface SecurityUserCallRankingItem {
  username: string;
  harness_calls: number;
  datahub_calls: number;
  total: number;
}

export type SecurityAuditEventKind =
  | 'login_failed'
  | 'login_locked'
  | 'ip_banned'
  | 'ip_unbanned'
  | 'account_unlocked'
  | 'rate_limited'
  | 'bearer_failed'
  | 'scanner_blocked'
  | string;

export interface SecurityAuditEventItem {
  id: string;
  ts: number;
  kind: SecurityAuditEventKind;
  ip: string;
  username?: string | null;
  path?: string | null;
  reason: string;
  detail?: string | null;
}

export interface SecurityOverviewResponse {
  summary: SecurityOverviewSummary;
  active_bans: SecurityActiveBanItem[];
  locked_accounts: SecurityLockedAccountItem[];
  user_call_ranking_24h: SecurityUserCallRankingItem[];
  events: SecurityAuditEventItem[];
}

export type SharedTemplateKind = 'skill' | 'report_template';

export interface SharedTemplateItem {
  id: string;
  kind: SharedTemplateKind;
  title: string;
  summary?: string;
  category?: string;
  content: string;
  published_by?: string;
  updated_at?: number | null;
}

export type HarnessClientKind = 'claude' | 'codex' | 'cursor';

export interface MCPTokensListResponse {
  items: ServerMCPTokenItem[];
  allowed?: boolean;
  endpoint_url?: string;
  last_connected_at?: number | null;
  last_client_hint?: string | null;
}
