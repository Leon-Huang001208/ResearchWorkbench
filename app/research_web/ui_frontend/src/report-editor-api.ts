export interface Revision {
  sha: string;
  task_id?: string;
  origin: string;
  at: number;
  workbook?: string;
  affected?: number;
  objects?: string[];
  matched?: number;
  missing?: number;
}

export interface Assignment {
  sent?: boolean;
  task_id: string;
  filename: string;
  revision: string;
  object_id: string;
  instruction: string;
  grant_id: string;
}

export type ReportCreateMode = 'scratch' | 'upload' | 'template' | 'research' | 'history';

export type EditorLayoutMode = 'three_pane' | 'focus' | 'split_agent';

export interface EditorLayoutPrefs {
  layout: EditorLayoutMode;
  leftCollapsed: boolean;
  rightCollapsed: boolean;
}

export interface ResearchSourceItem {
  kind: 'observation' | 'dossier' | 'strategy_run' | 'framework';
  kind_label: string;
  id: string;
  title: string;
  summary: string;
  updated_at?: number;
}

export interface ResearchSourcesResponse {
  items: ResearchSourceItem[];
  counts: Record<string, number>;
}

export type TemplateScope = 'full' | 'section' | 'block';
export type TemplateDimension = 'visual' | 'structure' | 'data' | 'analysis' | 'writing' | 'production';
export type TemplateSlotRole = 'fixed' | 'dynamic_numeric' | 'dynamic_narrative';

export interface ConfirmedBinding {
  kind: 'excel_cell' | 'excel_chart' | 'rwb_api' | 'analysis';
  workbook: string;
  sheet: string;
  coord: string;
  formula?: string | null;
  matched_token?: string;
  metric_label?: string;
  note?: string;
  confirmed_at?: number;
}

export interface SmartTemplateSlot {
  id: string;
  section: string;
  label: string;
  role: TemplateSlotRole;
  depth: 'L0' | 'L1' | 'L2' | 'L3' | 'L4' | 'L5';
  sample: string;
  pattern: string;
  samples: string[];
  binding_status: 'none' | 'auto_bound' | 'suggested' | 'ambiguous' | 'confirmed';
  candidates: Array<{
    workbook?: string;
    sheet?: string;
    coord?: string;
    value?: string;
    formula?: string | null;
    matched_token?: string;
  }>;
  confirmed_binding?: ConfirmedBinding | null;
}

export interface SmartUpdateImpactItem {
  id: string;
  object_id: string;
  section: string;
  kind: 'paragraph' | 'heading' | 'chart_title';
  metric_label: string;
  original: string;
  suggested: string;
  reason: string;
  sign_flipped: boolean;
  status: 'applied' | 'pending' | 'dismissed';
}

export interface SmartUpdateSummary {
  template_id: string;
  template_name: string;
  filename: string;
  update_mode: 'confirm_each' | 'classified_default' | 'auto';
  workbooks: string[];
  updated_numbers: Array<Record<string, unknown>>;
  updated_charts: Array<{
    workbook: string;
    matched: number;
    missing: number;
    editable_preserved?: boolean;
    note?: string;
  }>;
  preserved_images: Array<{
    id?: string;
    filename?: string;
    media_path?: string;
    preserved?: boolean;
    note?: string;
  }>;
  sign_flips: Array<Record<string, unknown>>;
  impact_items: SmartUpdateImpactItem[];
  applied_rules: Array<{
    id: string;
    title: string;
    category: string;
    audience?: string;
    section_scope?: string;
    rule_text: string;
  }>;
  auto_applied_count: number;
  pending_count: number;
  updated_at: number;
}

export interface StyleRuleItem {
  id: string;
  title: string;
  category: 'writing' | 'structure' | 'data' | 'visual' | 'analysis';
  audience: string;
  section_scope: string;
  rule_text: string;
  source_kind: 'manual_edit' | 'exemplar' | 'custom';
  source_diff?: { before: string; after: string } | null;
  status: 'proposed' | 'confirmed' | 'archived';
  template_ids: string[];
  workflow_ids: string[];
  created_at: number;
  updated_at: number;
  confirmed_at?: number | null;
}

export interface SmartTemplateSection {
  id: string;
  title: string;
  level: number;
  role: TemplateSlotRole;
  depth: 'L0' | 'L1' | 'L2' | 'L3' | 'L4' | 'L5';
  item_count: number;
  items: SmartTemplateSlot[];
}

export interface SmartTemplateExtractResponse {
  source_files: string[];
  multi_period: boolean;
  summary: {
    sections: number;
    fixed: number;
    dynamic_numeric: number;
    dynamic_narrative: number;
    charts: number;
    auto_bound: number;
    suggested: number;
    ambiguous: number;
  };
  sections: SmartTemplateSection[];
  rules: Record<string, unknown>;
}

export interface SmartTemplateItem {
  id: string;
  name: string;
  scope: TemplateScope;
  scope_label: string;
  summary: string;
  source_workflow?: string | null;
  source_files: string[];
  dimensions: TemplateDimension[];
  sections: SmartTemplateSection[];
  rules: Record<string, unknown>;
  created_at: number;
  updated_at: number;
}

export interface DetectedOfficeSummary {
  filename: string;
  format: string;
  groups: string[];
  group_count: number;
  text_count: number;
  table_count: number;
  chart_count: number;
  has_formulas: boolean;
  workbook?: string | null;
}

export interface CreationMetadata {
  mode: ReportCreateMode;
  prompt?: string;
  audience?: string;
  delivery_note?: string;
  source_run_id?: string | null;
  template_id?: string | null;
  template_title?: string;
  uploaded_files?: string[];
  detected?: DetectedOfficeSummary;
  research_sources?: Array<{
    kind: string;
    kind_label: string;
    id: string;
    title: string;
  }>;
}

export interface Period {
  id: string;
  workflow: string;
  period: string;
  updated: number;
  status: string;
  final: string;
  missing: string[];
  notes: string;
  artifacts: string[];
  editable?: boolean;
  editor?: {
    assignment?: Assignment;
    source?: string;
    creation?: CreationMetadata;
    smart_update?: SmartUpdateSummary;
    versions: Record<string, Revision[]>;
    reviews: Array<{ at: number; decision: string; notes: string }>;
  };
}

export interface ReportObject {
  id: string;
  group: string;
  label: string;
  value: string;
  kind: string;
  bold?: boolean;
  size?: number;
  after?: number;
  align?: string;
  formula?: string;
  source?: string;
}

export interface DraftFile {
  webhook?: {host: string; id: string} | null;
  revision: string;
  run: Period;
  items: ReportObject[];
  hasFormulas: boolean;
}

export interface OfficeConflict {
  id: string;
  label: string;
  web: string;
  office: string;
}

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

export function hasOfficeChangesSince(revisions: Revision[], base: string) {
  const index = revisions.map(v => v.sha).lastIndexOf(base);
  return index < 0 || revisions.slice(index + 1).some(v => v.origin === 'office');
}

const LAYOUT_STORAGE_PREFIX = 'rwb.reportEditor.layout.v1';

export function editorScenarioKey(filename: string, status: string, finalStatus: string): string {
  if (status === 'awaiting_review' || finalStatus === 'finalized') return 'review';
  const lower = (filename || '').toLowerCase();
  if (lower.endsWith('.pptx')) return 'pptx:edit';
  if (lower.endsWith('.xlsx')) return 'xlsx:edit';
  return 'docx:edit';
}

export function editorScenarioLabel(scenario: string): string {
  if (scenario === 'review') return '审阅视图';
  if (scenario === 'pptx:edit') return 'PPT 编辑';
  if (scenario === 'xlsx:edit') return 'Excel 底稿';
  return 'Word 编辑';
}

export function defaultLayoutPrefs(scenario: string): EditorLayoutPrefs {
  if (scenario === 'xlsx:edit') {
    return { layout: 'three_pane', leftCollapsed: false, rightCollapsed: true };
  }
  return { layout: 'three_pane', leftCollapsed: false, rightCollapsed: false };
}

function layoutStorageKey(): string {
  const user = (globalThis as { __RWB_USER_ID__?: string }).__RWB_USER_ID__ || 'local';
  return `${LAYOUT_STORAGE_PREFIX}.${user}`;
}

export function readLayoutPrefs(scenario: string): EditorLayoutPrefs {
  const fallback = defaultLayoutPrefs(scenario);
  try {
    const raw = globalThis.localStorage?.getItem(layoutStorageKey());
    if (!raw) return fallback;
    const parsed = JSON.parse(raw) as Record<string, Partial<EditorLayoutPrefs>>;
    const entry = parsed?.[scenario];
    if (!entry || typeof entry !== 'object') return fallback;
    const layout: EditorLayoutMode =
      entry.layout === 'focus' || entry.layout === 'split_agent' || entry.layout === 'three_pane'
        ? entry.layout
        : fallback.layout;
    return {
      layout,
      leftCollapsed: typeof entry.leftCollapsed === 'boolean' ? entry.leftCollapsed : fallback.leftCollapsed,
      rightCollapsed: typeof entry.rightCollapsed === 'boolean' ? entry.rightCollapsed : fallback.rightCollapsed,
    };
  } catch {
    return fallback;
  }
}

export function writeLayoutPrefs(scenario: string, prefs: EditorLayoutPrefs): void {
  try {
    const key = layoutStorageKey();
    const raw = globalThis.localStorage?.getItem(key);
    const map = raw ? (JSON.parse(raw) as Record<string, EditorLayoutPrefs>) : {};
    map[scenario] = prefs;
    globalThis.localStorage?.setItem(key, JSON.stringify(map));
  } catch {
    // Ignore storage quota or private-mode restrictions.
  }
}

export async function reportRequest<T>(url: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  headers.set('Accept', 'application/json');
  const user = (globalThis as { __RWB_USER_ID__?: string }).__RWB_USER_ID__;
  if (user) headers.set('X-RWB-Page-User', user);
  const method = (options.method || 'GET').toUpperCase();
  if (options.body || ['POST', 'PUT', 'PATCH', 'DELETE'].includes(method)) {
    headers.set('X-Research-User-Action', '?1');
    if (options.body && !(options.body instanceof FormData)) {
      headers.set('Content-Type', 'application/json');
    }
  }
  const response = await fetch(url, { ...options, headers, credentials: 'same-origin', cache: 'no-store' });
  const rawText = await response.text();
  let result: Record<string, unknown> = {};
  if (rawText.trim()) {
    try {
      result = JSON.parse(rawText) as Record<string, unknown>;
    } catch {
      if (!response.ok) {
        throw new Error(`报告请求失败（HTTP ${response.status}），请确认服务端已就绪`);
      }
      throw new Error('服务端返回了非 JSON 响应，请刷新页面重试');
    }
  }
  if (!response.ok) {
    const errObj = (result.error && typeof result.error === 'object' ? result.error : null) as
      | { message?: string; code?: string }
      | null;
    const error = new Error(
      errObj?.message ||
        (typeof result.message === 'string' && result.message) ||
        (typeof result.detail === 'string' && result.detail) ||
        (response.status === 409
          ? '稿件版本已变化，请重新核对'
          : `报告请求失败，HTTP ${response.status}`),
    );
    throw Object.assign(error, { code: errObj?.code });
  }
  return result as T;
}

export async function fileDigest(file: File) {
  const bytes = await crypto.subtle.digest('SHA-256', await file.arrayBuffer());
  return Array.from(new Uint8Array(bytes), byte => byte.toString(16).padStart(2, '0')).join('');
}

export type OfficeHandle = {
  getFile(): Promise<File>;
  createWritable(): Promise<{ write(blob: Blob): Promise<void>; close(): Promise<void>; abort(): Promise<void> }>;
};

export const pickOfficeFile = (globalThis as {
  showSaveFilePicker?: (options: { suggestedName: string }) => Promise<OfficeHandle>;
}).showSaveFilePicker?.bind(globalThis);

export async function writeOfficeCopy(handle: OfficeHandle, url: string, expected: string, previous?: string) {
  const resp = await fetch(url, { credentials: 'same-origin', cache: 'no-store' });
  if (!resp.ok) throw new Error('读取当前版本失败');
  const data = await resp.blob();
  if (await fileDigest(new File([data], 'draft')) !== expected) throw new Error('原稿版本已变化');
  const writer = await handle.createWritable();
  try {
    await writer.write(data);
    if (previous && await fileDigest(await handle.getFile()) !== previous) {
      throw new Error('本机副本刚刚更新，请重试以合并新修改');
    }
    await writer.close();
  } catch (error) {
    await writer.abort().catch(() => undefined);
    throw error;
  }
}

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

export type DeliveryChannelType =
  | 'download_bundle'
  | 'personal_library'
  | 'local_directory'
  | 'team_library'
  | 'knowledge_base'
  | 'feishu'
  | 'wecom'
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
  status: 'delivered' | 'registered' | 'failed' | 'blocked_acl' | 'blocked_not_finalized'
    | 'missing' | 'changed' | 'expired' | 'reapproval' | 'paused' | 'unknown' | 'accepted';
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

export type ExternalAgentKind = 'local_cli' | 'desktop_app' | 'webhook' | 'openai_compatible' | 'mcp';

export interface ExternalAgentProfile {
  id: string;
  name: string;
  kind: ExternalAgentKind;
  builtin?: boolean;
  description?: string;
  command?: string;
  args?: string[];
  input_mode?: 'arg' | 'stdin';
  app_path?: string;
  url_scheme?: string;
  mcp_config_path?: string;
  model?: string;
  model_flag?: string;
  working_dir?: string;
  url?: string;
  base_url?: string;
  api_key_env?: string;
  auth_env?: string;
  system_prompt?: string;
  headers?: Record<string, string>;
  timeout_seconds?: number;
  enabled?: boolean;
  resolved_command?: string;
  has_secret?: boolean;
  available: boolean;
  status: 'ready' | 'missing_binary' | 'needs_config' | 'unreachable';
  status_label: string;
}

export interface ExternalAgentsResponse {
  items: ExternalAgentProfile[];
  default_agent_id: string;
  workflow_default_agent_id: string;
  effective_default_agent_id: string;
  ready_count: number;
}

export interface AgentProbeResult {
  agent_id: string;
  status: string;
  available: boolean;
  resolved_command: string;
  version: string;
  latency_ms: number;
  message: string;
}

export interface AgentJobDiff {
  changed: boolean;
  original_chars: number;
  proposed_chars: number;
  numbers_preserved: boolean;
  original_numbers: string[];
  proposed_numbers: string[];
  unified_diff: string;
}

export interface AgentExecutionJob {
  job_id: string;
  run_id: string;
  workflow_id: string;
  filename: string;
  revision: string;
  task_kind: 'rewrite_object' | 'section_review' | 'custom_prompt';
  object_id: string;
  object_label: string;
  section_group: string;
  instruction: string;
  preserve_numbers: boolean;
  agent_id: string;
  agent_name: string;
  agent_kind: ExternalAgentKind;
  model: string;
  status: 'running' | 'completed' | 'handoff' | 'failed' | 'cancelled';
  original_text: string;
  proposed_text: string;
  handoff_prompt?: string;
  app_launched?: boolean;
  stderr_excerpt: string;
  error: string;
  diff: AgentJobDiff | null;
  applied: boolean;
  applied_revision: string;
  created_at: number;
  started_at: number;
  finished_at: number | null;
  duration_ms: number;
}

export interface DocumentPreviewStatus {
  available: boolean;
  converter: string | null;
  soffice_path?: string;
  pdftoppm_available: boolean;
  revision: string;
  filename: string;
  pdf_ready: boolean;
  page_count: number;
  cached?: boolean;
  duration_ms?: number;
}

export function fetchExternalAgents(api: string, workflowId = '') {
  const qs = workflowId ? `?workflow_id=${encodeURIComponent(workflowId)}` : '';
  return reportRequest<ExternalAgentsResponse>(`${api}/report-agents${qs}`);
}

export function saveExternalAgent(api: string, payload: Record<string, unknown>) {
  return reportRequest<ExternalAgentsResponse & { agent: ExternalAgentProfile }>(`${api}/report-agents`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function deleteExternalAgent(api: string, agentId: string) {
  return reportRequest<ExternalAgentsResponse>(`${api}/report-agents/${encodeURIComponent(agentId)}`, {
    method: 'DELETE',
  });
}

export function setDefaultExternalAgent(api: string, agentId: string, workflowId = '') {
  return reportRequest<ExternalAgentsResponse>(`${api}/report-agents/default`, {
    method: 'POST',
    body: JSON.stringify({ agent_id: agentId, workflow_id: workflowId }),
  });
}

export function probeExternalAgent(api: string, agentId: string) {
  return reportRequest<AgentProbeResult>(`${api}/report-agents/${encodeURIComponent(agentId)}/probe`, {
    method: 'POST',
  });
}

export function executeExternalAgentJob(
  api: string,
  runId: string,
  payload: {
    agent_id: string;
    filename: string;
    revision?: string;
    task_kind: 'rewrite_object' | 'section_review' | 'custom_prompt';
    object_id?: string;
    section_group?: string;
    instruction: string;
    preserve_numbers?: boolean;
    model_override?: string;
    wait_seconds?: number;
  },
) {
  return reportRequest<AgentExecutionJob>(`${api}/report-runs/${encodeURIComponent(runId)}/agent-execute`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function fetchAgentJob(api: string, jobId: string) {
  return reportRequest<AgentExecutionJob>(`${api}/report-agent-jobs/${encodeURIComponent(jobId)}`);
}

export function listRunAgentJobs(api: string, runId: string) {
  return reportRequest<{ items: AgentExecutionJob[] }>(
    `${api}/report-runs/${encodeURIComponent(runId)}/agent-jobs`,
  );
}

export function cancelAgentJob(api: string, jobId: string) {
  return reportRequest<AgentExecutionJob>(`${api}/report-agent-jobs/${encodeURIComponent(jobId)}/cancel`, {
    method: 'POST',
  });
}

export function applyAgentJob(
  api: string,
  jobId: string,
  payload: { revision?: string; override_text?: string; preserve_numbers?: boolean },
) {
  return reportRequest<{ job: AgentExecutionJob; revision: string; run: Period }>(
    `${api}/report-agent-jobs/${encodeURIComponent(jobId)}/apply`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
  );
}

export function fetchPreviewStatus(api: string, runId: string, filename: string) {
  return reportRequest<DocumentPreviewStatus>(
    `${api}/report-runs/${encodeURIComponent(runId)}/editor/${encodeURIComponent(filename)}/preview-status`,
  );
}

export function renderDocumentPreview(api: string, runId: string, filename: string, force = false) {
  const qs = force ? '?force=true' : '';
  return reportRequest<DocumentPreviewStatus>(
    `${api}/report-runs/${encodeURIComponent(runId)}/editor/${encodeURIComponent(filename)}/preview-render${qs}`,
    { method: 'POST' },
  );
}

export function openRunInEditor(api: string, runId: string) {
  return reportRequest<Period>(
    `${api}/report-runs/${encodeURIComponent(runId)}/editor/open`,
    { method: 'POST' },
  );
}
