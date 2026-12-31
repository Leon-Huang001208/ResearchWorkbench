export interface BridgeCacheStats {
  entries?: number;
  bytes?: number;
  hits?: number;
  misses?: number;
  max_bytes?: number;
}

export interface BridgeDeviceItem {
  connected: boolean;
  client_id?: string | null;
  device_name?: string | null;
  device_role?: 'primary' | 'data' | 'compute' | string | null;
  client_version?: string | null;
  latest_version?: string | null;
  update_available?: boolean;
  host_platform?: string | null;
  mode?: string | null;
  sources: string[];
  cache_stats?: BridgeCacheStats | null;
  reports_mounted?: boolean;
  reports_root_name?: string | null;
  disk_free_bytes?: number | null;
  last_seen_at?: number | null;
  pending_jobs?: number;
}

export interface BridgeStatusData {
  connected: boolean;
  device_count?: number;
  primary_client_id?: string | null;
  client_id?: string | null;
  device_name?: string | null;
  device_role?: string | null;
  client_version?: string | null;
  latest_version?: string | null;
  update_available?: boolean;
  host_platform?: string | null;
  mode?: string | null;
  sources: string[];
  cache_stats?: BridgeCacheStats | null;
  reports_mounted?: boolean;
  reports_root_name?: string | null;
  disk_free_bytes?: number | null;
  last_seen_at?: number | null;
  devices?: BridgeDeviceItem[];
}

export interface AccessTerminalItem {
  session_id: string;
  device_label: string;
  device_type: 'mobile' | 'tablet' | 'desktop' | 'unknown' | string;
  created_at: number;
  last_seen_at: number;
  expires_at: number;
  is_current: boolean;
}

export interface BridgeSourceDiagItem {
  ready: boolean;
  code: string;
  detail: string;
}

export interface BridgeDiagnoseData {
  client_version?: string;
  device_name?: string;
  device_role?: string;
  executed_by?: {
    client_id?: string;
    device_name?: string;
    device_role?: string;
    host_platform?: string;
  };
  sources?: string[];
  diagnostics?: Record<string, BridgeSourceDiagItem>;
  cache_stats?: BridgeCacheStats | null;
  reports?: { mounted?: boolean; root_name?: string | null; detail?: string };
}

export interface MCPTokenItem {
  id: string;
  label: string;
  token_prefix: string;
  created_at: number | string;
  expires_at?: number | string | null;
  last_used_at?: number | string | null;
  revoked: boolean;
}
