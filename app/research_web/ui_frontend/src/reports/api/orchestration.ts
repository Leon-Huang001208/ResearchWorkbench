export type ResearchDepthTier = 'L0' | 'L1' | 'L2' | 'L3' | 'L4' | 'L5';
export type GapPolicyMode = 'existing_only' | 'fill_gaps_on_demand' | 'full_framework_refresh';
export type CollaborationModeType = 'solo' | 'fixed_division' | 'lead_decides';
export type CapabilityTierType = 'required' | 'recommended' | 'optional' | 'disabled';

export interface CapabilityConstraintItem {
  id: string;
  name: string;
  kind: 'skill' | 'tool' | 'framework';
  tier: CapabilityTierType;
  scope: 'report' | 'section';
  section_id: string;
  note: string;
}

export interface SectionDepthRuleItem {
  section_id: string;
  section_title: string;
  depth: ResearchDepthTier;
  gap_policy?: GapPolicyMode | null;
  object_overrides?: Array<{ object_id: string; label: string; depth: ResearchDepthTier }>;
}

export interface SectionAssignmentItem {
  section_id: string;
  section_title: string;
  institute_group: string;
  institute_group_name?: string;
  executor: string;
  role: 'author' | 'co_researcher' | 'independent_reviewer';
  independent_review: boolean;
  notes: string;
}

export interface WorkflowOrchestrationConfig {
  workflow_id: string;
  default_depth: ResearchDepthTier;
  gap_policy: GapPolicyMode;
  section_depths: SectionDepthRuleItem[];
  collaboration_mode: CollaborationModeType;
  lead_agent: {
    name: string;
    connection_id: string;
    institute_group: string;
    institute_group_name?: string;
  };
  section_assignments: SectionAssignmentItem[];
  capability_constraints: CapabilityConstraintItem[];
  updated_at?: number | null;
}

export interface WorkflowOrchestrationResponse {
  workflow_id: string;
  config: WorkflowOrchestrationConfig;
  depth_tiers: Array<{ id: ResearchDepthTier; label: string; description: string }>;
  gap_policies: Array<{ id: GapPolicyMode; label: string }>;
  collaboration_modes: Array<{ id: CollaborationModeType; label: string }>;
  capability_tiers: Array<{ id: CapabilityTierType; label: string }>;
  institute_groups: Array<{ id: string; name: string; division: string; description?: string }>;
}

export interface RunCollaborationItem {
  id: string;
  section_id: string;
  section_title: string;
  institute_group: string;
  institute_group_name: string;
  executor: string;
  actual_executor: string;
  role: 'research' | 'independent_review' | 'verification';
  depth: ResearchDepthTier;
  instruction: string;
  status: 'pending' | 'running' | 'completed' | 'blocked' | 'cancelled';
  skills_used: string[];
  data_sources: string[];
  evidence_summary: string;
  conclusion: string;
  divergences: Array<{
    topic: string;
    viewpoint_a: string;
    viewpoint_b: string;
    resolved: boolean;
    resolution_note: string;
  }>;
  missing_sources: string[];
  affected_objects: Array<{ object_id: string; label: string; reason: string }>;
  preserved_other_sections: boolean;
  requested_at: number;
  updated_at: number;
}

export interface RunCollaborationsResponse {
  run_id: string;
  workflow_id: string;
  elevated_depths: Record<string, ResearchDepthTier>;
  items: RunCollaborationItem[];
  summary: {
    total: number;
    completed: number;
    blocked: number;
    unresolved_divergences: number;
    affected_objects: number;
  };
  institute_groups: Array<{ id: string; name: string; division: string }>;
  depth_tiers: Array<{ id: ResearchDepthTier; label: string; description: string }>;
}

export type TriggerConditionKind =
  | 'manual'
  | 'schedule'
  | 'trading_calendar'
  | 'data_ready'
  | 'file_arrived'
  | 'event_alert'
  | 'upstream_done';

export type RecoveryModeType = 'pause_on_failure' | 'auto_retry' | 'auto_diagnose_switch';
export type ModelPolicyPresetType = 'quality_first' | 'cost_first' | 'speed_first' | 'custom';
export type CostBasisType = 'actual' | 'estimated' | 'unknown';

export interface ProductionControlPolicy {
  workflow_id: string;
  combine_mode: 'all' | 'any';
  trigger_conditions: Array<{
    id: string;
    kind: TriggerConditionKind;
    label: string;
    required: boolean;
    target_ref: string;
    dedup_window_seconds: number;
  }>;
  recovery_policy: {
    mode: RecoveryModeType;
    max_retries: number;
    fallback_executors: Array<{
      executor: string;
      model: string;
      tools_override: string[];
      note: string;
    }>;
    require_human_on_scope_change: boolean;
  };
  model_policy: {
    preset: ModelPolicyPresetType;
    primary_model: string;
    fallback_models: string[];
    auto_route_by_complexity: boolean;
  };
  budget_policy: {
    max_cost_usd: number | null;
    max_duration_seconds: number | null;
    section_budgets: Array<{
      section_id: string;
      section_title: string;
      max_cost_usd: number | null;
      max_duration_seconds: number | null;
    }>;
    protect_core_first: boolean;
  };
  updated_at?: number | null;
}

export interface WorkflowProductionControlResponse {
  workflow_id: string;
  policy: ProductionControlPolicy;
  condition_kinds: Array<{ id: TriggerConditionKind; label: string }>;
  recovery_modes: Array<{ id: RecoveryModeType; label: string }>;
  model_presets: Array<{ id: ModelPolicyPresetType; label: string }>;
  cost_bases: Array<{ id: CostBasisType; label: string }>;
}

export interface RunBudgetControlResponse {
  run_id: string;
  workflow_id: string;
  policy: ProductionControlPolicy;
  budget: {
    total_cost_usd: number;
    actual_cost_usd: number;
    estimated_cost_usd: number;
    unknown_cost_entries: number;
    retry_cost_usd: number;
    total_duration_seconds: number;
    total_input_tokens: number;
    total_output_tokens: number;
    entry_count: number;
    max_cost_usd: number | null;
    max_duration_seconds: number | null;
    remaining_cost_usd: number | null;
    remaining_duration_seconds: number | null;
    budget_exceeded: boolean;
    paid_calls_paused: boolean;
    budget_pause_reason: string;
    protect_core_first: boolean;
  };
  usage_entries: Array<{
    id: string;
    at: number;
    step_id: string;
    section_id: string;
    executor: string;
    model: string;
    tool: string;
    input_tokens: number;
    output_tokens: number;
    cost_usd: number | null;
    cost_basis: CostBasisType;
    duration_seconds: number;
    is_retry: boolean;
    coverage_note: string;
  }>;
  signals: Array<{
    id: string;
    condition_kind: TriggerConditionKind;
    signal_key: string;
    source_note: string;
    is_correction: boolean;
    deduplicated: boolean;
    received_at: number;
  }>;
  update_count: number;
  dedup_count: number;
  correction_count: number;
  deferred_steps: string[];
  affected_recalc_targets: string[];
  recovery_events: Array<{
    id: string;
    at: number;
    step_id: string;
    error_code: string;
    failed_executor: string;
    action: string;
    next_executor: string | null;
    next_model: string | null;
    diagnosis: string;
    cumulative_cost_usd: number;
  }>;
}

export type QualityDimensionId =
  | 'data_accuracy'
  | 'data_timeliness'
  | 'content_consistency'
  | 'research_logic'
  | 'sources_citations'
  | 'writing_quality'
  | 'visual_layout'
  | 'file_integrity';

export type ReviewModeType =
  | 'personal'
  | 'multi_reviewer'
  | 'multi_stage'
  | 'independent_agent'
  | 'auto_finalize_on_pass';

export interface QualityPolicyConfig {
  workflow_id: string;
  review_mode: ReviewModeType;
  agent_auto_check: boolean;
  rules: Array<{
    dimension: QualityDimensionId;
    enabled: boolean;
    severity: 'blocker' | 'warning' | 'info';
    auto_fix_rule: 'manual' | 'suggest' | 'auto_fix';
    block_finalization: boolean;
  }>;
  updated_at?: number | null;
}

export interface WorkflowQualityPolicyResponse {
  workflow_id: string;
  policy: QualityPolicyConfig;
  dimensions: Array<{
    id: QualityDimensionId;
    label: string;
    description: string;
    default_severity: 'blocker' | 'warning' | 'info';
    default_block: boolean;
  }>;
  review_modes: Array<{ id: ReviewModeType; label: string }>;
}

export interface QualityIssueItem {
  id: string;
  dimension: QualityDimensionId;
  dimension_label: string;
  severity: 'blocker' | 'warning' | 'info';
  block_finalization: boolean;
  filename: string;
  object_id: string;
  location_label: string;
  title: string;
  detail: string;
  original_text: string;
  suggested_text: string;
  status: 'open' | 'fixed' | 'accepted_with_note';
  acceptance_note: string;
  resolved_at?: number | null;
}

export interface SixStateSummary {
  data_check: string;
  content_quality: string;
  file_quality: string;
  human_review: string;
  finalization: string;
  delivery: string;
  bound_revisions: Record<string, string>;
  can_finalize: boolean;
  blocking_reasons: string[];
}

export interface ReviewAnnotationItem {
  id: string;
  filename: string;
  object_id: string;
  label: string;
  comment: string;
  author: string;
  status: 'open' | 'resolved';
  before_revision: string;
  before_text: string;
  after_revision: string;
  after_text: string;
  verification_note: string;
  created_at: number;
  updated_at: number;
}

export interface RunReviewPackResponse {
  run_id: string;
  workflow_id: string;
  last_checked_at?: number | null;
  six_states: SixStateSummary;
  issues: QualityIssueItem[];
  annotations: ReviewAnnotationItem[];
  diff: {
    filename: string;
    from_revision: string | null;
    to_revision: string | null;
    changes: Array<{
      object_id: string;
      label: string;
      before: string;
      after: string;
    }>;
  };
}
