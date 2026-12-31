export type DeliveryChannelType =
  | 'download_bundle'
  | 'personal_library'
  | 'local_directory'
  | 'team_library'
  | 'knowledge_base'
  | 'feishu'
  | 'wecom'
  | 'dingtalk'
  | 'webhook'
  | 'email';

export type DeliveryContentProfileType =
  | 'full_with_workbook'
  | 'executive_summary'
  | 'customer_final_pdf'
  | 'report_only';

export interface DeliveryTargetRecord {
  id: string;
  label: string;
  recipient: string;
  channel: DeliveryChannelType;
  channel_id?: string;
  content_profile: DeliveryContentProfileType;
  formats: string[];
  destination: string;
  require_finalized: boolean;
  version_mode: 'pinned_version' | 'latest_finalized';
}

export interface DeliveryPlanRecord {
  id: string;
  workflow_id: string;
  name: string;
  description: string;
  schedule_hint: string;
  require_finalized: boolean;
  targets: DeliveryTargetRecord[];
  created_at: number;
  updated_at: number;
}

export interface DeliveryExecutionTargetResult {
  target_id: string;
  label: string;
  recipient: string;
  channel: DeliveryChannelType;
  content_profile: DeliveryContentProfileType;
  formats: string[];
  status:
    | 'delivered'
    | 'registered'
    | 'failed'
    | 'blocked_acl'
    | 'blocked_not_finalized'
    | 'missing'
    | 'changed'
    | 'expired'
    | 'reapproval'
    | 'paused'
    | 'unknown'
    | 'accepted';
  manifest?: { finalized: boolean; files: Array<{ name: string; sha256: string }> } | null;
  attempts?: Array<{ id: string; message: string }>;
  attempt_count: number;
  delivered_files: Array<{ name: string; sha256: string }>;
  message: string;
  last_attempt_at: number;
  delivered_at: number | null;
}

export interface DeliveryExecutionRecord {
  id: string;
  run_id: string;
  workflow_id: string;
  period: string;
  plan_id: string;
  plan_name: string;
  status: 'complete' | 'partial' | 'failed' | 'registered';
  counts: { total: number; registered: number; delivered: number; failed: number; blocked: number };
  results: DeliveryExecutionTargetResult[];
  retry_count: number;
  note: string;
  created_at: number;
  updated_at: number;
}

export interface WorkflowDeliveryPlansResponse {
  workflow_id: string;
  plans: DeliveryPlanRecord[];
  channels: Array<{ id: DeliveryChannelType; label: string; default_action: string }>;
  content_profiles: Array<{
    id: DeliveryContentProfileType;
    label: string;
    default_formats: string[];
    default_scope: string;
    require_finalized: boolean;
  }>;
  formats: string[];
}

export interface RunDeliveriesResponse {
  latest_finalized_run_id: string | null;
  run_id: string;
  workflow_id: string;
  executions: DeliveryExecutionRecord[];
  channels: Array<{ id: DeliveryChannelType; label: string; default_action: string }>;
  content_profiles: Array<{
    id: DeliveryContentProfileType;
    label: string;
    default_formats: string[];
    default_scope: string;
    require_finalized: boolean;
  }>;
  formats: string[];
}

export interface ConfiguredDeliveryChannel {
  id: string;
  name: string;
  kind: string;
  delivery_channel: 'feishu' | 'wecom' | 'dingtalk' | 'webhook' | 'email';
  enabled: boolean;
  configured: boolean;
}

export interface ConfiguredDeliveryChannelsResponse {
  items: ConfiguredDeliveryChannel[];
  total: number;
}

export interface DeliveryPreviewTargetItem {
  target_id: string;
  label: string;
  recipient: string;
  channel: string;
  channel_id?: string;
  channel_name?: string;
  content_profile: string;
  content_profile_label?: string;
  formats: string[];
  status: 'ready' | 'blocked_acl' | 'blocked_unfinalized' | 'channel_unconfigured' | string;
  reason: string;
  files: Array<{ name: string; sha256: string }>;
  message_preview: string;
}

export interface DeliveryPreviewRequest {
  plan_id?: string;
  targets?: Array<Partial<DeliveryTargetRecord> & { channel: DeliveryChannelType }>;
  principal_id?: string;
  principal_groups?: string[];
  is_admin?: boolean;
  note?: string;
  dry_run?: true;
}

export interface DeliveryPreviewResponse {
  run_id: string;
  workflow_id: string;
  period: string;
  dry_run: true;
  plan_id: string;
  plan_name: string;
  finalization_status: string;
  can_execute: boolean;
  counts: {
    total: number;
    ready: number;
    blocked_acl: number;
    blocked_unfinalized: number;
    channel_unconfigured: number;
  };
  targets: DeliveryPreviewTargetItem[];
}
