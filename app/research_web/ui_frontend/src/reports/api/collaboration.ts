export type ReportSpaceType = 'personal' | 'team' | 'project';
export type ReportShareScope =
  | 'customer_pdf'
  | 'report_body'
  | 'section'
  | 'evidence'
  | 'workbook'
  | 'annotations';
export type ReportRolePreset =
  | 'group_reader'
  | 'strategy_reviewer'
  | 'data_verifier'
  | 'co_author'
  | 'custom';

export interface ReportSpaceMember {
  principal_id: string;
  principal_type: 'user' | 'group';
  label: string;
  role: 'lead_author' | 'member' | 'reviewer' | 'reader';
}

export interface WorkflowAccessPolicy {
  workflow_id: string;
  space_type: ReportSpaceType;
  owner_id: string;
  admin_personal_access: 'explicit_only' | 'audit_metadata' | 'full';
  default_member_actions: string[];
  members: ReportSpaceMember[];
  updated_at?: number | null;
}

export interface ShareGrantRecord {
  id: string;
  principal_type: 'user' | 'group' | 'project';
  principal_id: string;
  principal_label: string;
  role_preset: ReportRolePreset;
  actions: string[];
  resource_scope: ReportShareScope;
  section_ref: string;
  filename: string;
  version_mode: 'pinned_version' | 'subscribe_future';
  pinned_revision: string;
  visible_summary: string;
  granted_by: string;
  note: string;
  status: 'active' | 'revoked';
  created_at: number;
  revoked_at?: number | null;
  revoke_reason?: string;
}

export interface ChapterAssignmentRecord {
  section_id: string;
  title: string;
  owner: string;
  collaborators: string[];
  assigned_agent: string;
  reviewer: string;
  due_at: string;
  progress_pct: number;
  status: 'todo' | 'in_progress' | 'in_review' | 'merged';
  granted_actions: string[];
  notes: string;
  updated_at: number;
}

export interface ConflictRecord {
  id: string;
  filename: string;
  object_id: string;
  section_label: string;
  base_text: string;
  candidates: Array<{
    id: string;
    author: string;
    author_kind: 'human' | 'agent';
    text: string;
    created_at: number;
  }>;
  status: 'open' | 'merged';
  merged_text: string;
  merged_by: string;
  merged_revision: string;
  created_at: number;
  merged_at?: number | null;
}

export interface WorkflowAccessPolicyResponse {
  workflow_id: string;
  policy: WorkflowAccessPolicy;
  space_types: Array<{ id: ReportSpaceType; label: string; description: string }>;
  permissions: Array<{ id: string; label: string; group: string }>;
  resource_scopes: Array<{ id: ReportShareScope; label: string; sensitive: string }>;
  role_presets: Array<{
    id: ReportRolePreset;
    label: string;
    description: string;
    default_scope: ReportShareScope;
    actions: string[];
  }>;
}

export interface RunCollaborationResponse extends WorkflowAccessPolicyResponse {
  run_id: string;
  period: string;
  grants: ShareGrantRecord[];
  chapters: ChapterAssignmentRecord[];
  conflicts: ConflictRecord[];
  delivery_audit_records: Array<{
    id: string;
    principal_id: string;
    channel: string;
    filename: string;
    revision: string;
    note: string;
    recorded_at: number;
  }>;
}

export interface AccessCheckResponse {
  run_id: string;
  principal_id: string;
  action: string;
  resource_scope: ReportShareScope;
  allowed: boolean;
  basis: string;
  matched_grant_id: string | null;
  reason: string;
  effective_actions: string[];
  visible_excerpts: Array<{
    filename: string;
    object_id: string;
    locator: string;
    kind: string;
    text: string;
    revision: string;
  }>;
  delivery_audit_count: number;
}

export interface KnowledgePolicyRecord {
  workflow_id: string;
  auto_ingest_on_finalize: boolean;
  ingest_scopes: string[];
  include_drafts: boolean;
  include_annotations: boolean;
  include_workbook: boolean;
  extraction_rules: string[];
  default_symbols: string[];
  default_sector: string;
  default_tags: string[];
  updated_at?: number | null;
}

export interface WorkflowKnowledgePolicyResponse {
  workflow_id: string;
  policy: KnowledgePolicyRecord;
  scope_catalog: Array<{ id: string; label: string; default: string }>;
  attribution_catalog: Array<{ id: string; label: string }>;
}

export interface ReportViewpointRecord {
  id: string;
  run_id: string;
  workflow_id: string;
  workflow_name: string;
  period: string;
  published_at: number;
  author: string;
  method_used: string;
  executor: string;
  quote: string;
  latest_quote: string;
  symbols: string[];
  sector: string;
  time_window: string;
  metric: string;
  benchmark: string;
  invalidation_condition: string;
  classification: 'quantifiable' | 'qualitative_pending';
  pending_reason: string;
  evidence_ref: {
    filename: string;
    object_id: string;
    locator: string;
    revision: string;
    chart_ref: string;
  };
  original_revision: string;
  latest_revision: string;
  status: 'open' | 'matured_correct' | 'matured_incorrect' | 'invalidated' | 'superseded';
  verification: null | {
    outcome: string;
    actual_value: string;
    benchmark_value: string;
    attribution: string;
    review_note: string;
    verified_by: string;
    verified_at: number;
  };
  correction_notes: Array<{
    at: number;
    previous_quote: string;
    updated_quote: string;
    revision: string;
    note: string;
  }>;
}

export interface ViewpointScorecard {
  sample_total: number;
  quantifiable_count: number;
  qualitative_pending_count: number;
  matured_count: number;
  open_quantifiable_count: number;
  correct_count: number;
  hit_rate: number | null;
  attributions: Record<string, number>;
  pending_reasons: string[];
}

export interface ReportLibrarySearchResponse {
  total: number;
  latest_only: boolean;
  principal_filtered: boolean;
  items: Array<{
    run_id: string;
    workflow_id: string;
    workflow_name: string;
    period: string;
    space_type: ReportSpaceType;
    finalization_status: string;
    status: string;
    author: string;
    symbols: string[];
    sector: string;
    tags: string[];
    artifacts: string[];
    kb_ingested: boolean;
    kb_revision: string;
    viewpoint_count: number;
    correction_count: number;
    updated_at: number;
  }>;
}

export interface ViewpointTraceResponse {
  query: string;
  symbol: string;
  principal_filtered: boolean;
  earliest_match: ReportViewpointRecord | null;
  timeline: ReportViewpointRecord[];
  scorecard: ViewpointScorecard;
}

export interface SyncedViewpointItem {
  viewpoint_id: string;
  claim_id: string;
  target_kind: string;
  target_id: string;
  title: string;
  stance: string;
  classification: string;
  already_synced: boolean;
}

export interface SyncViewpointsToLogicResponse {
  run_id: string;
  workflow_id: string;
  period: string;
  logic_available: boolean;
  synced_count: number;
  skipped_count: number;
  synced_at: number;
  items: SyncedViewpointItem[];
  message: string;
}
