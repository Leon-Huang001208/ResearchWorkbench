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

export type ResearchSourceKind =
  | 'fingpt'
  | 'logic'
  | 'market'
  | 'intel'
  | 'strategy'
  | 'observation'
  | 'dossier'
  | 'strategy_run'
  | 'framework'
  | string;

export interface ResearchSourceItem {
  kind: ResearchSourceKind;
  kind_label: string;
  id: string;
  title: string;
  summary: string;
  updated_at?: number;
  source_module?: string;
  source_kind?: string;
  meta?: Record<string, unknown>;
  citation_hint?: string | Record<string, unknown>;
}

export interface ResearchSourcesResponse {
  items: ResearchSourceItem[];
  counts: Record<string, number>;
  total?: number;
  filters?: { kind: string | null; q: string };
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
  table_id?: string;
  table_row?: number;
  table_col?: number;
  point_index?: number;
  anchor_after?: string;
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
    throw Object.assign(error, { code: errObj?.code, status: response.status });
  }
  return result as T;
}

export function isRouteNotMountedError(err: unknown): boolean {
  if (!err || typeof err !== 'object') return false;
  const status = (err as { status?: unknown }).status;
  return status === 404 || status === 405 || status === 501;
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

export const HARNESS_SETTINGS_HREF = '#/settings';

export type ExternalAgentKind = 'local_cli' | 'desktop_app' | 'webhook' | 'openai_compatible' | 'mcp';
export type SharedHarnessKind = ExternalAgentKind | 'external_dsh';

export interface ExternalAgentProfile {
  id: string;
  name: string;
  kind: ExternalAgentKind;
  harness_kind?: SharedHarnessKind;
  builtin?: boolean;
  description?: string;
  adapter_type?: string;
  tier?: string;
  command?: string;
  args?: string[];
  input_mode?: 'arg' | 'stdin';
  app_path?: string;
  url_scheme?: string;
  mcp_config_path?: string;
  model?: string;
  default_model?: string;
  available_models?: string[];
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
  supports_streaming?: boolean;
  source_registry?: 'shared_harnesses' | 'legacy_report_agents';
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
  reason?: string;
}

interface SharedHarnessRawItem {
  id?: string;
  name?: string;
  kind?: string;
  builtin?: boolean;
  description?: string;
  adapter_type?: string;
  tier?: string;
  command?: string;
  args?: string[];
  input_mode?: 'arg' | 'stdin';
  app_path?: string;
  url_scheme?: string;
  mcp_config_path?: string;
  model?: string;
  default_model?: string;
  available_models?: string[];
  model_flag?: string;
  working_dir?: string;
  url?: string;
  base_url?: string;
  endpoint_url?: string;
  transport?: string;
  effective_transport?: string;
  api_key_env?: string;
  auth_env?: string;
  system_prompt?: string;
  headers?: Record<string, string>;
  timeout_seconds?: number;
  enabled?: boolean;
  resolved_command?: string;
  executable_path?: string;
  has_secret?: boolean;
  supports_streaming?: boolean;
  available?: boolean;
  status?: string;
  status_label?: string;
}

interface SharedHarnessesResponse {
  items?: SharedHarnessRawItem[];
  default_agent_id?: string;
  workflow_default_agent_id?: string;
  effective_default_agent_id?: string;
  preference?: { harness_id?: string; model?: string };
}

function mapSharedHarnessStatus(status?: string): ExternalAgentProfile['status'] {
  if (status === 'ready') return 'ready';
  if (status === 'unconfigured' || status === 'needs_config') return 'needs_config';
  if (status === 'not_installed' || status === 'disabled' || status === 'missing_binary') {
    return 'missing_binary';
  }
  return 'unreachable';
}

function normalizeSharedHarnessKind(
  kind?: string,
  transport?: string,
): { kind: ExternalAgentKind; harnessKind: SharedHarnessKind } {
  if (kind === 'external_dsh') {
    const isRemote = transport === 'http' || transport === 'ws';
    return { kind: isRemote ? 'webhook' : 'local_cli', harnessKind: 'external_dsh' };
  }
  if (
    kind === 'local_cli' ||
    kind === 'desktop_app' ||
    kind === 'webhook' ||
    kind === 'openai_compatible' ||
    kind === 'mcp'
  ) {
    return { kind, harnessKind: kind };
  }
  return { kind: 'local_cli', harnessKind: 'local_cli' };
}

export function normalizeSharedHarnessesResponse(
  raw: SharedHarnessesResponse,
): ExternalAgentsResponse {
  const sourceItems = Array.isArray(raw.items) ? raw.items : [];
  const items: ExternalAgentProfile[] = [];
  for (const entry of sourceItems) {
    if (!entry || typeof entry !== 'object') continue;
    if (entry.kind === 'desktop_app') continue;
    const { kind, harnessKind } = normalizeSharedHarnessKind(
      entry.kind,
      entry.effective_transport || entry.transport,
    );
    const id = String(entry.id || '').trim();
    if (!id) continue;
    const status = mapSharedHarnessStatus(entry.status);
    const available = typeof entry.available === 'boolean' ? entry.available : status === 'ready';
    const model = String(entry.model || entry.default_model || '').trim();
    items.push({
      id,
      name: String(entry.name || id),
      kind,
      harness_kind: harnessKind,
      builtin: entry.builtin,
      description: entry.description,
      adapter_type: entry.adapter_type,
      tier: entry.tier,
      command: entry.command,
      args: Array.isArray(entry.args) ? entry.args : undefined,
      input_mode: entry.input_mode,
      app_path: entry.app_path,
      url_scheme: entry.url_scheme,
      mcp_config_path: entry.mcp_config_path,
      model,
      default_model: String(entry.default_model || model),
      available_models: Array.isArray(entry.available_models) ? entry.available_models : undefined,
      model_flag: entry.model_flag,
      working_dir: entry.working_dir,
      url: entry.url || entry.endpoint_url,
      base_url: entry.base_url || entry.endpoint_url,
      api_key_env: entry.api_key_env,
      auth_env: entry.auth_env,
      system_prompt: entry.system_prompt,
      headers: entry.headers,
      timeout_seconds: entry.timeout_seconds,
      enabled: entry.enabled,
      resolved_command: entry.resolved_command || entry.executable_path,
      has_secret: entry.has_secret,
      supports_streaming: entry.supports_streaming,
      source_registry: 'shared_harnesses',
      available,
      status,
      status_label: String(entry.status_label || (available ? '已就绪' : '待配置')),
    });
  }

  const validIds = new Set(items.map((item) => item.id));
  const preferredId = String(
    raw.preference?.harness_id || raw.effective_default_agent_id || raw.default_agent_id || '',
  ).trim();
  const defaultAgentId = preferredId && validIds.has(preferredId) ? preferredId : '';
  const workflowDefaultId =
    raw.workflow_default_agent_id && validIds.has(raw.workflow_default_agent_id)
      ? raw.workflow_default_agent_id
      : '';
  const firstReady = items.find((item) => item.available)?.id || items[0]?.id || '';
  const effectiveDefaultId = workflowDefaultId || defaultAgentId || firstReady;
  const readyCount = items.filter((item) => item.available).length;

  return {
    items,
    default_agent_id: defaultAgentId,
    workflow_default_agent_id: workflowDefaultId,
    effective_default_agent_id: effectiveDefaultId,
    ready_count: readyCount,
  };
}

export async function fetchExternalAgents(
  api: string,
  workflowId = '',
): Promise<ExternalAgentsResponse> {
  try {
    const shared = await reportRequest<SharedHarnessesResponse>(`${api}/harnesses?scope=reports`);
    return normalizeSharedHarnessesResponse(shared);
  } catch (err) {
    if (!isRouteNotMountedError(err)) {
      throw err;
    }
    const qs = workflowId ? `?workflow_id=${encodeURIComponent(workflowId)}` : '';
    return reportRequest<ExternalAgentsResponse>(`${api}/report-agents${qs}`);
  }
}

export function fetchResearchSources(
  api: string,
  params?: { kind?: string; q?: string },
  signal?: AbortSignal,
): Promise<ResearchSourcesResponse> {
  const query = new URLSearchParams();
  if (params?.kind && params.kind !== 'all') query.set('kind', params.kind);
  if (params?.q && params.q.trim()) query.set('q', params.q.trim());
  const qs = query.toString();
  return reportRequest<ResearchSourcesResponse>(
    `${api}/report-runs/editor/sources${qs ? `?${qs}` : ''}`,
    { signal },
  );
}

export type HandoffSourceKind =
  | 'strategy_run'
  | 'pit_cockpit'
  | 'logic_thesis'
  | 'experiment'
  | 'dossier'
  | 'observation'
  | 'framework';

export interface FrozenPoolSnapshotInput {
  pool_id: string;
  snapshot_id: string;
  as_of: string;
  members: string[];
  snapshot_sha256?: string;
  source_contract?: 'watchlist_run_snapshot' | 'market_pool_snapshot';
  execution_id?: string;
}

export interface HandoffEvidenceRefInput {
  evidence_id: string;
  origin_kind:
    | 'knowledge_original'
    | 'datahub_capture'
    | 'strategy_artifact'
    | 'dossier_attachment';
  source_kind?: string;
  source_ref?: string;
  capture_ref?: string;
  sha256?: string;
  as_of?: string;
  label?: string;
  as_knowledge_original?: boolean;
}

export interface HandoffDeclaredGap {
  code: string;
  detail: string;
  severity?: 'info' | 'warning' | 'blocking';
  message?: string;
}

export interface HandoffCitationInput {
  source_kind?: string;
  source_id: string;
  source_version?: string;
  source_label?: string;
  metric_key?: string;
  captured_value?: string;
  captured_unit?: string;
  captured_at?: string;
  target_kind?: 'paragraph' | 'chart' | 'table' | 'judgment' | 'report_level';
}

export interface HandoffSectionInput {
  id?: string;
  heading: string;
  markdown?: string;
  body?: string;
  citations?: HandoffCitationInput[];
}

export interface DraftHandoffPayload {
  source_kind: HandoffSourceKind;
  source_run_id: string;
  source_version?: string;
  source_snapshot_ref?: string;
  source_title?: string;
  source_route?: string;
  request_id?: string;
  save_as_new?: boolean;
  workflow_id?: string | null;
  space_type?: ReportSpaceType;
  title?: string;
  period?: string;
  summary?: string;
  markdown?: string;
  sections?: HandoffSectionInput[];
  citations?: HandoffCitationInput[];
  universe_version?: string;
  frozen_pool_snapshot?: FrozenPoolSnapshotInput | null;
  evidence_refs?: HandoffEvidenceRefInput[];
  declared_gaps?: HandoffDeclaredGap[];
  claim_versions?: string[];
  data_as_of?: string;
  expected_account_id?: string | null;
}

export interface HandoffNormalizedSection {
  id: string;
  heading: string;
  text: string;
  citations?: HandoffCitationInput[];
}

export interface HandoffEvidenceItem {
  evidence_id: string;
  origin_kind: string;
  source_kind?: string;
  source_ref?: string;
  capture_ref?: string;
  sha256?: string;
  as_of?: string;
  label?: string;
}

export interface HandoffProvenance {
  source_kind: string;
  source_run_id: string;
  source_version?: string;
  source_snapshot_ref?: string;
  source_route?: string;
  universe_version?: string;
  frozen_pool_snapshot?: FrozenPoolSnapshotInput | null;
  knowledge_originals?: HandoffEvidenceItem[];
  datahub_captures?: HandoffEvidenceItem[];
  other_evidence?: HandoffEvidenceItem[];
  claim_versions?: string[];
  data_as_of?: string;
}

export interface ReportHandoffPreviewResponse {
  preview_id: string;
  persisted: false;
  in_formal_report_list: false;
  approved: boolean;
  sent: boolean;
  auto_delivery_triggered: boolean;
  account_id?: string;
  title: string;
  period: string;
  workflow_id?: string | null;
  sections: HandoffNormalizedSection[];
  markdown_preview: string;
  provenance: HandoffProvenance;
  has_gaps: boolean;
  gaps: HandoffDeclaredGap[];
  generated_at?: number;
  fallback_local?: boolean;
}

export interface ReportHandoffDraftResponse {
  draft_id: string;
  run_id: string;
  workflow_id: string;
  period: string;
  title: string;
  status: string;
  finalization_status: string;
  delivery_status: string;
  approved: boolean;
  sent: boolean;
  auto_delivery_triggered: boolean;
  persisted: boolean;
  in_formal_report_list: boolean;
  created: boolean;
  idempotent_replay: boolean;
  editor_url: string;
  source_handoff?: HandoffProvenance & {
    draft_id?: string;
    workflow_id?: string;
    request_id?: string;
    save_as_new?: boolean;
    source_title?: string;
    title?: string;
    created_at?: number;
  };
  has_gaps: boolean;
  gaps: HandoffDeclaredGap[];
  citations_count?: number;
  updated_at?: number;
}

export interface ReportHandoffDraftListResponse {
  items: ReportHandoffDraftResponse[];
  total?: number;
}

export function previewReportHandoff(
  api: string,
  payload: DraftHandoffPayload,
  signal?: AbortSignal,
): Promise<ReportHandoffPreviewResponse> {
  return reportRequest<ReportHandoffPreviewResponse>(`${api}/report-runs/handoffs/preview`, {
    method: 'POST',
    body: JSON.stringify(payload),
    signal,
  });
}

export function createReportHandoffDraft(
  api: string,
  payload: DraftHandoffPayload,
  options?: { idempotencyKey?: string; signal?: AbortSignal },
): Promise<ReportHandoffDraftResponse> {
  const key = (options?.idempotencyKey || payload.request_id || '').trim();
  const headers: Record<string, string> = {
    'X-Research-User-Action': '?1',
  };
  if (key) {
    headers['Idempotency-Key'] = key;
  }
  const bodyPayload: DraftHandoffPayload = key
    ? { ...payload, request_id: payload.request_id || key }
    : payload;
  return reportRequest<ReportHandoffDraftResponse>(`${api}/report-runs/handoffs/drafts`, {
    method: 'POST',
    headers,
    body: JSON.stringify(bodyPayload),
    signal: options?.signal,
  });
}

export function listReportHandoffDrafts(
  api: string,
  params?: {
    request_id?: string;
    source_kind?: string;
    source_run_id?: string;
    limit?: number;
  },
  signal?: AbortSignal,
): Promise<ReportHandoffDraftListResponse> {
  const query = new URLSearchParams();
  if (params?.request_id) query.set('request_id', params.request_id);
  if (params?.source_kind) query.set('source_kind', params.source_kind);
  if (params?.source_run_id) query.set('source_run_id', params.source_run_id);
  if (typeof params?.limit === 'number' && Number.isFinite(params.limit)) {
    query.set('limit', String(params.limit));
  }
  const qs = query.toString();
  return reportRequest<ReportHandoffDraftListResponse>(
    `${api}/report-runs/handoffs/drafts${qs ? `?${qs}` : ''}`,
    { signal },
  );
}

export function getReportRunHandoff(
  api: string,
  runId: string,
  signal?: AbortSignal,
): Promise<ReportHandoffDraftResponse> {
  return reportRequest<ReportHandoffDraftResponse>(
    `${api}/report-runs/${encodeURIComponent(runId)}/handoff`,
    { signal },
  );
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

// ============================================================================
// Phase 2 (Scheme 1): Unified Office Native Add-in & Web Reader Companion APIs
// ============================================================================

export type OfficeHostKind = 'word' | 'excel' | 'powerpoint' | 'web_preview';

export interface OfficeBootstrapHarness {
  id: string;
  name: string;
  kind: string;
  model: string;
  available: boolean;
  enabled: boolean;
  is_default: boolean;
}

export interface OfficeBootstrapStyleRule {
  id: string;
  title: string;
  category: string;
  instruction: string;
  status: string;
}

export interface OfficeBootstrapRun {
  id: string;
  workflow: string;
  workflow_name: string;
  period: string;
  status: string;
  artifacts: string[];
}

export interface OfficeHostCapabilities {
  platform: string;
  macos_office_available: boolean;
  installed_apps: string[];
  sideload_manifest_url: string;
  sideload_command: string;
}

export interface OfficeBootstrapResponse {
  harnesses: OfficeBootstrapHarness[];
  default_harness_id: string;
  style_rules: OfficeBootstrapStyleRule[];
  confirmed_rules_count: number;
  active_runs: OfficeBootstrapRun[];
  host_capabilities: OfficeHostCapabilities;
}

export interface OfficeDiffSegment {
  op: 'eq' | 'del' | 'ins';
  text: string;
}

export interface CompanionNumericIssue {
  category: string;
  severity: string;
  description: string;
  original_value?: string;
  proposed_value?: string;
  suggested_fix?: string;
}

export interface CompanionNumericCheck {
  status: 'consistent' | 'changed' | 'warning';
  original_numbers: string[];
  proposed_numbers: string[];
  issues: CompanionNumericIssue[];
  checked_at: number;
}

export interface WordReplaceParagraphOp {
  op_id: string;
  kind: 'word_replace_paragraph';
  target_index: number;
  object_id?: string | null;
  original_text: string;
  new_text: string;
  use_track_changes: true;
  reason: string;
  diff_segments: OfficeDiffSegment[];
  numeric_check?: CompanionNumericCheck;
}

export interface WordInsertAfterOp {
  op_id: string;
  kind: 'word_insert_after';
  target_index: number;
  object_id?: string | null;
  new_text: string;
  style?: string;
  use_track_changes: true;
  reason: string;
  numeric_check?: CompanionNumericCheck;
}

export interface WordAddCommentOp {
  op_id: string;
  kind: 'word_add_comment';
  target_index: number;
  object_id?: string | null;
  anchor_text: string;
  comment_text: string;
  reason: string;
}

export interface ExcelSetValuesOp {
  op_id: string;
  kind: 'excel_set_values';
  sheet_name: string;
  address: string;
  values: unknown[][];
  reason: string;
  numeric_check?: CompanionNumericCheck;
}

export interface ExcelAddNoteOp {
  op_id: string;
  kind: 'excel_add_note';
  sheet_name: string;
  address: string;
  note_text: string;
  reason: string;
}

export interface PptReplaceTextOp {
  op_id: string;
  kind: 'ppt_replace_text';
  slide_index: number;
  shape_id: string;
  original_text: string;
  new_text: string;
  reason: string;
  numeric_check?: CompanionNumericCheck;
}

export type OfficeOperation =
  | WordReplaceParagraphOp
  | WordInsertAfterOp
  | WordAddCommentOp
  | ExcelSetValuesOp
  | ExcelAddNoteOp
  | PptReplaceTextOp;

export interface OfficeCompanionStepEvent {
  turn_id: string;
  stage: string;
  label: string;
  detail?: string;
  at: number;
}

export interface OfficeCompanionTurn {
  turn_id: string;
  role: 'user' | 'assistant';
  content: string;
  host?: OfficeHostKind;
  harness_id?: string;
  model?: string;
  duration_ms?: number;
  token_usage?: Record<string, number> | null;
  steps?: OfficeCompanionStepEvent[];
  operations?: OfficeOperation[];
  numeric_check?: CompanionNumericCheck | null;
  created_at: number;
}

export interface OfficeThreadResponse {
  doc_key: string;
  turns: OfficeCompanionTurn[];
  confirmed_rules_count: number;
  updated_at: number;
}

export interface OfficeDocumentContext {
  title?: string;
  paragraphs?: Array<{ index: number; object_id?: string | null; text: string }>;
  tables?: Array<{ index: number; rows: string[][] }>;
  excel_sheet?: {
    name: string;
    address?: string;
    values?: unknown[][];
    formulas?: unknown[][];
  };
  ppt_slide?: {
    slide_index: number;
    shapes: Array<{ shape_id: string; text: string }>;
  };
}

export interface OfficeSelectionPayload {
  text?: string;
  location?: string;
  object_id?: string | null;
  paragraph_index?: number | null;
}

export interface OfficeCompanionStreamRequest {
  host: OfficeHostKind;
  doc_key: string;
  run_id?: string | null;
  instruction: string;
  harness_id?: string;
  model?: string;
  selection?: OfficeSelectionPayload | null;
  document_context?: OfficeDocumentContext | null;
  attach_run_workbook?: boolean;
}

export interface OfficeCompanionStreamCallbacks {
  onStep?: (ev: OfficeCompanionStepEvent) => void;
  onDelta?: (ev: { turn_id: string; text: string }) => void;
  onOperations?: (ev: {
    turn_id: string;
    operations: OfficeOperation[];
    numeric_check: CompanionNumericCheck;
  }) => void;
  onDone?: (ev: { turn_id: string; turn: OfficeCompanionTurn; thread_length: number }) => void;
  onError?: (ev: { turn_id?: string; code: string; message: string }) => void;
}

export interface ApplyWebCompanionOperationItem {
  op_id: string;
  kind: 'word_replace_paragraph' | 'word_insert_after' | 'ppt_replace_text';
  object_id?: string | null;
  target_index?: number | null;
  new_text: string;
}

export interface ApplyWebCompanionOperationsRequest {
  filename?: string | null;
  expected_revision?: string | null;
  doc_key?: string | null;
  turn_id?: string | null;
  operations: ApplyWebCompanionOperationItem[];
}

export interface ApplyWebCompanionOperationsResponse {
  run_id: string;
  filename: string;
  revision: string;
  applied_op_ids: string[];
  applied_count: number;
  run: Period;
}

export interface OpenRunInOfficeResponse {
  ok: boolean;
  app: 'Microsoft Word' | 'Microsoft Excel' | 'Microsoft PowerPoint' | string;
  filename: string;
  launched: boolean;
}

export function fetchOfficeBootstrap(
  api: string,
  signal?: AbortSignal,
): Promise<OfficeBootstrapResponse> {
  return reportRequest<OfficeBootstrapResponse>(`${api}/office-addin/bootstrap`, { signal });
}

export function fetchOfficeThread(
  api: string,
  docKey: string,
  signal?: AbortSignal,
): Promise<OfficeThreadResponse> {
  return reportRequest<OfficeThreadResponse>(
    `${api}/office-addin/threads/${encodeURIComponent(docKey)}`,
    { signal },
  );
}

export function clearOfficeThread(
  api: string,
  docKey: string,
): Promise<{ doc_key: string; cleared: boolean }> {
  return reportRequest<{ doc_key: string; cleared: boolean }>(
    `${api}/office-addin/threads/${encodeURIComponent(docKey)}`,
    {
      method: 'DELETE',
      headers: { 'X-Research-User-Action': '?1' },
    },
  );
}

function dispatchOfficeSseFrame(frame: string, callbacks: OfficeCompanionStreamCallbacks): void {
  const lines = frame.split(/\r?\n/);
  let eventName = 'message';
  const dataLines: string[] = [];
  for (const rawLine of lines) {
    if (!rawLine || rawLine.startsWith(':')) continue;
    if (rawLine.startsWith('event:')) {
      eventName = rawLine.slice(6).trim();
    } else if (rawLine.startsWith('data:')) {
      dataLines.push(rawLine.slice(5).trimStart());
    }
  }
  if (!dataLines.length) return;
  const rawData = dataLines.join('\n').trim();
  if (!rawData || rawData === '[DONE]') return;
  let parsed: Record<string, unknown>;
  try {
    parsed = JSON.parse(rawData) as Record<string, unknown>;
  } catch {
    return;
  }
  if (eventName === 'step') {
    callbacks.onStep?.(parsed as unknown as OfficeCompanionStepEvent);
  } else if (eventName === 'delta') {
    callbacks.onDelta?.(parsed as unknown as { turn_id: string; text: string });
  } else if (eventName === 'operations') {
    callbacks.onOperations?.(
      parsed as unknown as {
        turn_id: string;
        operations: OfficeOperation[];
        numeric_check: CompanionNumericCheck;
      },
    );
  } else if (eventName === 'done') {
    callbacks.onDone?.(
      parsed as unknown as { turn_id: string; turn: OfficeCompanionTurn; thread_length: number },
    );
  } else if (eventName === 'error') {
    callbacks.onError?.(
      parsed as unknown as { turn_id?: string; code: string; message: string },
    );
  }
}

export async function streamOfficeCompanion(
  api: string,
  payload: OfficeCompanionStreamRequest,
  callbacks: OfficeCompanionStreamCallbacks,
  signal?: AbortSignal,
): Promise<void> {
  const headers = new Headers({
    Accept: 'text/event-stream',
    'Content-Type': 'application/json',
    'X-Research-User-Action': '?1',
  });
  const user = (globalThis as { __RWB_USER_ID__?: string }).__RWB_USER_ID__;
  if (user) headers.set('X-RWB-Page-User', user);

  const response = await fetch(`${api}/office-addin/stream`, {
    method: 'POST',
    headers,
    body: JSON.stringify(payload),
    credentials: 'same-origin',
    cache: 'no-store',
    signal,
  });

  if (!response.ok) {
    const rawText = await response.text().catch(() => '');
    let errMessage = `AI 助手请求失败（HTTP ${response.status}）`;
    let errCode = 'office_companion_stream_error';
    if (rawText.trim()) {
      try {
        const parsed = JSON.parse(rawText) as {
          error?: { message?: string; code?: string };
          message?: string;
          detail?: string;
        };
        errMessage = parsed.error?.message || parsed.message || parsed.detail || errMessage;
        errCode = parsed.error?.code || errCode;
      } catch {
        // Keep HTTP fallback message.
      }
    }
    callbacks.onError?.({ code: errCode, message: errMessage });
    throw Object.assign(new Error(errMessage), { code: errCode, status: response.status });
  }

  if (!response.body) {
    const fullText = await response.text();
    for (const chunk of fullText.split(/\r?\n\r?\n/)) {
      if (chunk.trim()) dispatchOfficeSseFrame(chunk, callbacks);
    }
    return;
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder('utf-8');
  let buffer = '';
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const parts = buffer.split(/\r?\n\r?\n/);
      buffer = parts.pop() || '';
      for (const frame of parts) {
        if (frame.trim()) dispatchOfficeSseFrame(frame, callbacks);
      }
    }
    buffer += decoder.decode();
    if (buffer.trim()) {
      dispatchOfficeSseFrame(buffer, callbacks);
    }
  } finally {
    reader.releaseLock();
  }
}

export function applyWebCompanionOperations(
  api: string,
  runId: string,
  payload: ApplyWebCompanionOperationsRequest,
): Promise<ApplyWebCompanionOperationsResponse> {
  return reportRequest<ApplyWebCompanionOperationsResponse>(
    `${api}/report-runs/${encodeURIComponent(runId)}/companion/apply-operations`,
    {
      method: 'POST',
      headers: { 'X-Research-User-Action': '?1' },
      body: JSON.stringify(payload),
    },
  );
}

export function openRunInOffice(
  api: string,
  runId: string,
  filename?: string | null,
): Promise<OpenRunInOfficeResponse> {
  return reportRequest<OpenRunInOfficeResponse>(
    `${api}/report-runs/${encodeURIComponent(runId)}/open-in-office`,
    {
      method: 'POST',
      headers: { 'X-Research-User-Action': '?1' },
      body: JSON.stringify({ filename: filename || null }),
    },
  );
}

export function getOfficeManifestUrl(api: string, origin?: string): string {
  const qs = origin ? `?origin=${encodeURIComponent(origin)}` : '';
  return `${api}/office-addin/manifest.xml${qs}`;
}

// ============================================================================
// Phase 3: R29/R34 Citations & Corrections, 3-Route Refresh, Zero-LLM Rules
// Check, Delivery Dry-Run/Channels & Logic OS Viewpoint Sync
// ============================================================================

export type CitationTargetKind = 'paragraph' | 'chart' | 'table' | 'judgment' | 'report_level';

export interface RunCitationRecord {
  citation_id: string;
  filename: string;
  object_id: string;
  target_kind: CitationTargetKind;
  section_label: string;
  source_kind: string;
  source_id: string;
  source_version: string;
  source_label: string;
  metric_key: string;
  captured_value: string;
  captured_unit: string;
  captured_at: string;
  status?: string;
  updated_at?: number;
}

export interface RunCitationInput {
  citation_id?: string;
  filename?: string;
  object_id?: string;
  target_kind?: CitationTargetKind;
  section_label?: string;
  source_kind: string;
  source_id: string;
  source_version?: string;
  source_label?: string;
  metric_key?: string;
  captured_value?: string;
  captured_unit?: string;
  captured_at?: string;
}

export interface RunCitationsResponse {
  run_id: string;
  workflow_id?: string;
  count: number;
  citations: RunCitationRecord[];
}

export interface CorrectionEventInput {
  correction_id?: string;
  source_kind: string;
  source_id: string;
  source_label?: string;
  old_version?: string;
  new_version?: string;
  old_value?: string;
  new_value?: string;
  diff_summary?: string;
  affected_keys?: string[];
  unlocalizable?: boolean;
  occurred_at?: string;
  run_ids?: string[];
}

export interface CorrectionImpactTarget {
  target_id: string;
  citation_id: string;
  filename: string;
  object_id: string;
  target_kind: CitationTargetKind;
  section_label: string;
  locator: string;
  metric_key: string;
  current_text: string;
  old_value: string;
  new_value: string;
  old_version: string;
  new_version: string;
  diff_source: string;
  diff_summary: string;
  suggested_text: string;
  sign_flipped: boolean;
  direction_flips: string[];
  revision: string;
}

export interface CorrectionImpactAnalysis {
  analysis_id: string;
  correction_id: string;
  run_id: string;
  workflow_id: string;
  period: string;
  title: string;
  status: string;
  finalization_status: string;
  is_finalized: boolean;
  requires_new_version: boolean;
  original_finalized_preserved: boolean;
  source_kind: string;
  source_id: string;
  old_version: string;
  new_version: string;
  old_value: string;
  new_value: string;
  diff_source: string;
  diff_summary: string;
  impact_scope: 'localized' | 'whole_report_review_required';
  whole_report_review_required: boolean;
  unaffected_sections_confirmed: boolean;
  unlocalizable_reasons: string[];
  review_warning: string;
  affected_count: number;
  targets: CorrectionImpactTarget[];
  correction_notice_sent: boolean;
  auto_delivery_triggered: boolean;
  analyzed_at: number;
}

export interface CorrectionAnalyzeResponse {
  correction_id: string;
  source_kind: string;
  source_id: string;
  old_version: string;
  new_version: string;
  affected_run_count: number;
  impacts: CorrectionImpactAnalysis[];
  correction_notice_sent: boolean;
  auto_delivery_triggered: boolean;
}

export interface ApplyCorrectionPayload {
  analysis_id: string;
  selected_target_ids: string[];
  overrides?: Record<string, string>;
  expected_revision?: string | null;
  expected_revisions?: Record<string, string>;
  new_period?: string;
  acknowledge_whole_report_review?: boolean;
  revision_notes?: string;
}

export interface CorrectionNoticeHandoff {
  notice_candidate_id: string;
  status: string;
  auto_sent: boolean;
  requires_separate_delivery_auth: boolean;
  correction_id: string;
  analysis_id: string;
  original_run_id: string;
  target_run_id: string;
  created_new_version: boolean;
  diff_source: string;
  updated_target_ids: string[];
  skipped_target_ids: string[];
  whole_report_review_required: boolean;
  created_at: number;
}

export interface ApplyCorrectionResponse {
  original_run_id: string;
  target_run_id: string;
  workflow_id: string;
  created_new_version: boolean;
  original_finalized_preserved: boolean;
  status: string;
  finalization_status: string;
  delivery_status: string;
  requires_recheck: boolean;
  requires_reapproval: boolean;
  applied_target_ids: string[];
  skipped_target_ids: string[];
  applied_details: Array<Record<string, unknown>>;
  preserved_annotations_count: number;
  whole_report_review_required: boolean;
  unaffected_sections_confirmed: boolean;
  correction_notice_sent: boolean;
  auto_delivery_triggered: boolean;
  correction_notice_handoff: CorrectionNoticeHandoff;
}

export type PeriodicRefreshRouteId = 'datahub_pit' | 'excel_upload' | 'wind_excel';

export interface PeriodicRefreshRouteInfo {
  id: PeriodicRefreshRouteId;
  label: string;
  available: boolean;
  status: 'ready' | 'degraded' | 'platform_unavailable' | string;
  reason: string;
  mac_native: boolean;
  pit_available?: boolean;
  market_cache_available?: boolean;
  attached_workbooks?: string[];
  last_snapshot_sha256?: string;
  last_refreshed_at?: number;
}

export interface PeriodicRefreshAutomationSummary {
  combine_mode: string;
  trigger_conditions_count: number;
  trigger_labels: string[];
  correction_window_active: boolean;
  correction_window_reason: string;
  pending_signals_count: number;
  dependency_status: 'ready' | 'waiting' | 'blocked_correction_window' | string;
}

export interface PeriodicRefreshStatusResponse {
  run_id: string;
  workflow_id: string;
  period: string;
  host_platform: string;
  routes: PeriodicRefreshRouteInfo[];
  automation_summary: PeriodicRefreshAutomationSummary;
  last_refresh: {
    route: string;
    snapshot_sha256: string;
    refreshed_at: number;
    metrics_count: number;
  } | null;
}

export interface TriggerPeriodicRefreshRequest {
  route: PeriodicRefreshRouteId;
  workbook?: string;
}

export interface PeriodicRefreshMetricItem {
  key: string;
  label: string;
  value: unknown;
  unit: string;
  as_of: string;
  source: string;
}

export interface TriggerPeriodicRefreshResponse {
  ok: boolean;
  run_id: string;
  route: PeriodicRefreshRouteId;
  snapshot_file?: string;
  snapshot_sha256?: string;
  refreshed_at?: number;
  metrics_count?: number;
  metrics?: PeriodicRefreshMetricItem[];
  sources?: string[];
  degraded?: boolean;
  degraded_reason?: string;
  attached_workbooks?: string[];
  smart_update_ready?: boolean;
  smart_update_hint?: string;
}

export interface DeterministicRulesIssue {
  issue_id: string;
  category:
    | 'fabricated_number'
    | 'unit_mismatch'
    | 'period_mismatch'
    | 'orphan_or_low_precision_citation'
    | 'source_diversity_warning'
    | string;
  severity: 'blocker' | 'warning' | 'info' | string;
  object_id: string;
  location: string;
  description: string;
  snippet: string;
  suggested_fix: string;
}

export interface DeterministicRulesCheckResponse {
  run_id: string;
  filename?: string;
  checked_at: number;
  citation_coverage: number;
  numeric_consistency_rate: number;
  total_numbers_checked?: number;
  matched_numbers_count?: number;
  bound_citations_count?: number;
  issue_count: number;
  blocker_count: number;
  warning_count: number;
  issues: DeterministicRulesIssue[];
  summary: string;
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

export function fetchRunCitations(
  api: string,
  runId: string,
  signal?: AbortSignal,
): Promise<RunCitationsResponse> {
  return reportRequest<RunCitationsResponse>(
    `${api}/report-runs/${encodeURIComponent(runId)}/citations`,
    { signal },
  );
}

export function saveRunCitations(
  api: string,
  runId: string,
  citations: RunCitationInput[],
  replaceAll = true,
): Promise<RunCitationsResponse> {
  return reportRequest<RunCitationsResponse>(
    `${api}/report-runs/${encodeURIComponent(runId)}/citations`,
    {
      method: 'PUT',
      headers: { 'X-Research-User-Action': '?1' },
      body: JSON.stringify({ citations, replace_all: replaceAll }),
    },
  );
}

export function analyzeGlobalCorrections(
  api: string,
  event: CorrectionEventInput,
): Promise<CorrectionAnalyzeResponse> {
  return reportRequest<CorrectionAnalyzeResponse>(`${api}/report-runs/corrections/analyze`, {
    method: 'POST',
    body: JSON.stringify(event),
  });
}

export function analyzeRunCorrection(
  api: string,
  runId: string,
  event: CorrectionEventInput,
): Promise<CorrectionAnalyzeResponse> {
  return reportRequest<CorrectionAnalyzeResponse>(
    `${api}/report-runs/${encodeURIComponent(runId)}/corrections/analyze`,
    {
      method: 'POST',
      body: JSON.stringify(event),
    },
  );
}

export function applyRunCorrection(
  api: string,
  runId: string,
  payload: ApplyCorrectionPayload,
): Promise<ApplyCorrectionResponse> {
  return reportRequest<ApplyCorrectionResponse>(
    `${api}/report-runs/${encodeURIComponent(runId)}/corrections/apply`,
    {
      method: 'POST',
      headers: { 'X-Research-User-Action': '?1' },
      body: JSON.stringify(payload),
    },
  );
}

export function fetchRefreshStatus(
  api: string,
  runId: string,
  signal?: AbortSignal,
): Promise<PeriodicRefreshStatusResponse> {
  return reportRequest<PeriodicRefreshStatusResponse>(
    `${api}/report-runs/${encodeURIComponent(runId)}/refresh-status`,
    { signal },
  );
}

export function triggerPeriodicRefresh(
  api: string,
  runId: string,
  payload: TriggerPeriodicRefreshRequest,
): Promise<TriggerPeriodicRefreshResponse> {
  return reportRequest<TriggerPeriodicRefreshResponse>(
    `${api}/report-runs/${encodeURIComponent(runId)}/refresh-data`,
    {
      method: 'POST',
      headers: { 'X-Research-User-Action': '?1' },
      body: JSON.stringify(payload),
    },
  );
}

export function runDeterministicRulesCheck(
  api: string,
  runId: string,
  options?: { filename?: string; workbook?: string },
): Promise<DeterministicRulesCheckResponse> {
  return reportRequest<DeterministicRulesCheckResponse>(
    `${api}/report-runs/${encodeURIComponent(runId)}/rules-check`,
    {
      method: 'POST',
      headers: { 'X-Research-User-Action': '?1' },
      body: JSON.stringify(options || {}),
    },
  );
}

export function fetchDeliveryChannels(
  api: string,
  signal?: AbortSignal,
): Promise<ConfiguredDeliveryChannelsResponse> {
  return reportRequest<ConfiguredDeliveryChannelsResponse>(
    `${api}/report-runs/delivery-channels`,
    { signal },
  );
}

export function previewDeliveryExecution(
  api: string,
  runId: string,
  payload: DeliveryPreviewRequest,
): Promise<DeliveryPreviewResponse> {
  return reportRequest<DeliveryPreviewResponse>(
    `${api}/report-runs/${encodeURIComponent(runId)}/deliveries/preview`,
    {
      method: 'POST',
      body: JSON.stringify({ ...payload, dry_run: true }),
    },
  );
}

export function syncRunViewpointsToLogic(
  api: string,
  runId: string,
  options?: { theme_slug?: string },
): Promise<SyncViewpointsToLogicResponse> {
  return reportRequest<SyncViewpointsToLogicResponse>(
    `${api}/report-runs/${encodeURIComponent(runId)}/viewpoints/sync-logic`,
    {
      method: 'POST',
      headers: { 'X-Research-User-Action': '?1' },
      body: JSON.stringify(options || {}),
    },
  );
}

// ============================================================================
// Phase R-2: Placeholder JSON Rules & Single-Slot Rerun, OOXML Engine,
// Modern Markdown Export (PDF / Reference-DOCX) & Versioned Template Packages
// ============================================================================

export type ReasoningEffortLevel = '' | 'low' | 'medium' | 'high' | 'max';

export interface KnowledgeScopeRule {
  mode: 'all' | 'selected' | 'none';
  kb_ids: string[];
  doc_ids: string[];
  time_window_days: number | null;
}

export interface RagConfigRule {
  enabled: boolean;
  top_k: number;
  chunk_size: number;
  hybrid_alpha: number;
}

export interface RerankRule {
  enabled: boolean;
  model: string;
  top_n: number;
}

export interface SemanticFilterRule {
  enabled: boolean;
  min_score: number;
  include_topics: string[];
  exclude_topics: string[];
}

export type DataBindingKind = 'datahub' | 'pit' | 'excel_cell' | 'excel_chart' | 'metric';

export interface DataBindingRule {
  kind: DataBindingKind;
  source: string;
  workbook: string;
  sheet: string;
  coord: string;
  metric_key: string;
  label: string;
  as_of: string;
}

export interface SlotConstraintsRule {
  min_chars: number | null;
  max_chars: number | null;
  preserve_numbers: boolean;
  forbidden_terms: string[];
  tone: string;
  require_citations: boolean;
}

export interface PlaceholderSlotRulePayload {
  slot_id: string;
  label: string;
  section: string;
  filename: string;
  object_id: string;
  placeholder_key: string;
  replace_mode: 'paragraph' | 'token';
  prompt: string;
  keywords: string[];
  knowledge_scope: KnowledgeScopeRule;
  rag_config: RagConfigRule;
  rerank: RerankRule;
  semantic_filter: SemanticFilterRule;
  data_bindings: DataBindingRule[];
  constraints: SlotConstraintsRule;
}

export interface PlaceholderSlotRule extends PlaceholderSlotRulePayload {
  current_value?: string;
  has_custom_rule?: boolean;
  updated_at?: number;
}

export interface RunPlaceholdersResponse {
  run_id: string;
  filename: string;
  format: string;
  revision: string;
  slot_count: number;
  placeholder_count: number;
  configured_count: number;
  slots: PlaceholderSlotRule[];
}

export interface RerunPlaceholderSlotRequest {
  filename?: string;
  revision?: string;
  mode?: 'agent' | 'data_only' | 'override';
  agent_id?: string;
  model_override?: string;
  reasoning_effort?: ReasoningEffortLevel;
  extra_instruction?: string;
  override_text?: string | null;
  auto_apply?: boolean;
  preserve_numbers?: boolean | null;
  wait_seconds?: number;
}

export interface PlaceholderConstraintIssue {
  code: string;
  detail: string;
  severity: 'blocking' | 'warning' | string;
  terms?: string[];
}

export interface ResolvedSlotBinding {
  kind: string;
  label: string;
  value: unknown;
  unit: string;
  as_of: string;
  resolved: boolean;
  source_workbook?: string;
}

export interface RerunPlaceholderSlotResponse {
  ok: boolean;
  status: 'completed' | 'handoff' | string;
  run_id: string;
  filename: string;
  slot_id: string;
  object_id?: string;
  revision: string;
  original_text?: string;
  proposed_text?: string;
  updated_paragraph?: string;
  handoff_prompt?: string;
  diff?: {
    changed: boolean;
    original_chars: number;
    proposed_chars: number;
    unified_diff: string;
  };
  resolved_bindings?: ResolvedSlotBinding[];
  constraint_checks?: {
    passed: boolean;
    char_count: number;
    numbers_preserved: boolean;
    issues: PlaceholderConstraintIssue[];
  };
  applied: boolean;
  execution?: Record<string, unknown>;
  run?: Period | null;
}

export function sanitizePlaceholderRulePayload(
  slot: PlaceholderSlotRule | PlaceholderSlotRulePayload,
): PlaceholderSlotRulePayload {
  return {
    slot_id: slot.slot_id || '',
    label: slot.label || '',
    section: slot.section || '',
    filename: slot.filename || '',
    object_id: slot.object_id || '',
    placeholder_key: slot.placeholder_key || '',
    replace_mode: slot.replace_mode === 'token' ? 'token' : 'paragraph',
    prompt: slot.prompt || '',
    keywords: Array.isArray(slot.keywords) ? slot.keywords.map(String) : [],
    knowledge_scope: {
      mode:
        slot.knowledge_scope?.mode === 'selected' || slot.knowledge_scope?.mode === 'none'
          ? slot.knowledge_scope.mode
          : 'all',
      kb_ids: Array.isArray(slot.knowledge_scope?.kb_ids)
        ? slot.knowledge_scope.kb_ids.map(String)
        : [],
      doc_ids: Array.isArray(slot.knowledge_scope?.doc_ids)
        ? slot.knowledge_scope.doc_ids.map(String)
        : [],
      time_window_days:
        typeof slot.knowledge_scope?.time_window_days === 'number' &&
        Number.isFinite(slot.knowledge_scope.time_window_days)
          ? slot.knowledge_scope.time_window_days
          : null,
    },
    rag_config: {
      enabled: Boolean(slot.rag_config?.enabled ?? true),
      top_k: Number.isFinite(Number(slot.rag_config?.top_k)) ? Number(slot.rag_config.top_k) : 8,
      chunk_size: Number.isFinite(Number(slot.rag_config?.chunk_size))
        ? Number(slot.rag_config.chunk_size)
        : 800,
      hybrid_alpha: Number.isFinite(Number(slot.rag_config?.hybrid_alpha))
        ? Number(slot.rag_config.hybrid_alpha)
        : 0.5,
    },
    rerank: {
      enabled: Boolean(slot.rerank?.enabled ?? false),
      model: slot.rerank?.model || '',
      top_n: Number.isFinite(Number(slot.rerank?.top_n)) ? Number(slot.rerank.top_n) : 5,
    },
    semantic_filter: {
      enabled: Boolean(slot.semantic_filter?.enabled ?? false),
      min_score: Number.isFinite(Number(slot.semantic_filter?.min_score))
        ? Number(slot.semantic_filter.min_score)
        : 0.65,
      include_topics: Array.isArray(slot.semantic_filter?.include_topics)
        ? slot.semantic_filter.include_topics.map(String)
        : [],
      exclude_topics: Array.isArray(slot.semantic_filter?.exclude_topics)
        ? slot.semantic_filter.exclude_topics.map(String)
        : [],
    },
    data_bindings: Array.isArray(slot.data_bindings)
      ? slot.data_bindings.map((b) => ({
          kind: b.kind || 'datahub',
          source: b.source || '',
          workbook: b.workbook || '',
          sheet: b.sheet || '',
          coord: b.coord || '',
          metric_key: b.metric_key || '',
          label: b.label || '',
          as_of: b.as_of || '',
        }))
      : [],
    constraints: {
      min_chars:
        typeof slot.constraints?.min_chars === 'number' &&
        Number.isFinite(slot.constraints.min_chars)
          ? slot.constraints.min_chars
          : null,
      max_chars:
        typeof slot.constraints?.max_chars === 'number' &&
        Number.isFinite(slot.constraints.max_chars)
          ? slot.constraints.max_chars
          : null,
      preserve_numbers: Boolean(slot.constraints?.preserve_numbers ?? false),
      forbidden_terms: Array.isArray(slot.constraints?.forbidden_terms)
        ? slot.constraints.forbidden_terms.map(String)
        : [],
      tone: slot.constraints?.tone || '',
      require_citations: Boolean(slot.constraints?.require_citations ?? false),
    },
  };
}

export function fetchRunPlaceholders(
  api: string,
  runId: string,
  filename = '',
  signal?: AbortSignal,
): Promise<RunPlaceholdersResponse> {
  const qs = filename ? `?filename=${encodeURIComponent(filename)}` : '';
  return reportRequest<RunPlaceholdersResponse>(
    `${api}/report-runs/${encodeURIComponent(runId)}/placeholders${qs}`,
    { signal },
  );
}

export function saveRunPlaceholderRule(
  api: string,
  runId: string,
  slotId: string,
  rule: PlaceholderSlotRule | PlaceholderSlotRulePayload,
): Promise<{ ok: boolean; run_id: string; filename: string; slot: PlaceholderSlotRule }> {
  return reportRequest(
    `${api}/report-runs/${encodeURIComponent(runId)}/placeholders/${encodeURIComponent(slotId)}`,
    {
      method: 'PUT',
      headers: { 'X-Research-User-Action': '?1' },
      body: JSON.stringify(sanitizePlaceholderRulePayload(rule)),
    },
  );
}

export function bulkSaveRunPlaceholders(
  api: string,
  runId: string,
  payload: { filename?: string; slots: Array<PlaceholderSlotRule | PlaceholderSlotRulePayload>; replace_all?: boolean },
): Promise<RunPlaceholdersResponse> {
  return reportRequest<RunPlaceholdersResponse>(
    `${api}/report-runs/${encodeURIComponent(runId)}/placeholders`,
    {
      method: 'PUT',
      headers: { 'X-Research-User-Action': '?1' },
      body: JSON.stringify({
        filename: payload.filename || '',
        slots: payload.slots.map(sanitizePlaceholderRulePayload),
        replace_all: Boolean(payload.replace_all),
      }),
    },
  );
}

export function deleteRunPlaceholderRule(
  api: string,
  runId: string,
  slotId: string,
): Promise<{ deleted: boolean; run_id: string; slot_id: string }> {
  return reportRequest(
    `${api}/report-runs/${encodeURIComponent(runId)}/placeholders/${encodeURIComponent(slotId)}`,
    {
      method: 'DELETE',
      headers: { 'X-Research-User-Action': '?1' },
    },
  );
}

export function rerunRunPlaceholderSlot(
  api: string,
  runId: string,
  slotId: string,
  payload: RerunPlaceholderSlotRequest,
): Promise<RerunPlaceholderSlotResponse> {
  return reportRequest<RerunPlaceholderSlotResponse>(
    `${api}/report-runs/${encodeURIComponent(runId)}/placeholders/${encodeURIComponent(slotId)}/rerun`,
    {
      method: 'POST',
      headers: { 'X-Research-User-Action': '?1' },
      body: JSON.stringify(payload),
    },
  );
}

// --- Engine 1: OOXML Embedded Charts & Excel Writeback ---

export interface OoxmlChartInfo {
  chart_part: string;
  chart_index: number;
  chart_type: string;
  title: string;
  embedded_workbook: string;
  external_workbook: string;
  series: Array<Record<string, unknown>>;
}

export interface InspectOoxmlChartsResponse {
  filename: string;
  chart_count: number;
  charts: OoxmlChartInfo[];
}

export function inspectRunOoxmlCharts(
  api: string,
  runId: string,
  filename: string,
  signal?: AbortSignal,
): Promise<InspectOoxmlChartsResponse> {
  return reportRequest<InspectOoxmlChartsResponse>(
    `${api}/report-runs/${encodeURIComponent(runId)}/ooxml/${encodeURIComponent(filename)}/charts`,
    { signal },
  );
}

export function updateRunOoxmlCharts(
  api: string,
  runId: string,
  filename: string,
  payload: Record<string, unknown>,
): Promise<Record<string, unknown>> {
  return reportRequest<Record<string, unknown>>(
    `${api}/report-runs/${encodeURIComponent(runId)}/ooxml/${encodeURIComponent(filename)}/charts/update`,
    {
      method: 'POST',
      headers: { 'X-Research-User-Action': '?1' },
      body: JSON.stringify(payload),
    },
  );
}

export function writebackRunOoxmlWorkbook(
  api: string,
  runId: string,
  filename: string,
  payload: Record<string, unknown>,
): Promise<Record<string, unknown>> {
  return reportRequest<Record<string, unknown>>(
    `${api}/report-runs/${encodeURIComponent(runId)}/ooxml/${encodeURIComponent(filename)}/workbook/writeback`,
    {
      method: 'POST',
      headers: { 'X-Research-User-Action': '?1' },
      body: JSON.stringify(payload),
    },
  );
}

// --- Engine 2: Modern Markdown Export (PDF + Reference-DOCX) ---

export interface ModernExportCapabilities {
  host_platform: string;
  pdf: {
    primary_engine: string;
    typst: { available: boolean; path?: string };
    weasyprint: { available: boolean };
    html_paged_soffice: { available: boolean; path?: string };
    reportlab: { available: boolean };
  };
  docx: {
    primary_engine: string;
    pandoc: { available: boolean; path?: string };
    python_docx: { available: boolean };
    default_zinc_reference_doc: boolean;
  };
}

export interface ModernExportRequest {
  format: 'pdf' | 'docx';
  filename?: string;
  markdown?: string;
  title?: string;
  subtitle?: string;
  period?: string;
  author?: string;
  prefer_engine?: string;
  reference_doc?: string;
  save_as_artifact?: boolean;
  download?: boolean;
}

export interface ModernExportMetadataResponse {
  ok: boolean;
  run_id: string;
  format: 'pdf' | 'docx';
  filename: string;
  size_bytes: number;
  sha256: string;
  saved_as_artifact: boolean;
  engine_used: string;
  fallback_used: boolean;
  degraded_reason?: string;
  available_engines?: ModernExportCapabilities;
}

export interface ModernExportDownloadResult {
  blob: Blob;
  filename: string;
  engineUsed: string;
  sha256: string;
}

export function fetchModernExportCapabilities(
  api: string,
  signal?: AbortSignal,
): Promise<ModernExportCapabilities> {
  return reportRequest<ModernExportCapabilities>(`${api}/report-runs/export/capabilities`, {
    signal,
  });
}

export function exportRunModernMetadata(
  api: string,
  runId: string,
  payload: Omit<ModernExportRequest, 'download'>,
): Promise<ModernExportMetadataResponse> {
  return reportRequest<ModernExportMetadataResponse>(
    `${api}/report-runs/${encodeURIComponent(runId)}/export/modern`,
    {
      method: 'POST',
      headers: { 'X-Research-User-Action': '?1' },
      body: JSON.stringify({ ...payload, download: false }),
    },
  );
}

export async function downloadRunModernExport(
  api: string,
  runId: string,
  payload: Omit<ModernExportRequest, 'download'>,
): Promise<ModernExportDownloadResult> {
  const headers = new Headers({
    'Content-Type': 'application/json',
    'X-Research-User-Action': '?1',
  });
  const user = (globalThis as { __RWB_USER_ID__?: string }).__RWB_USER_ID__;
  if (user) headers.set('X-RWB-Page-User', user);

  const response = await fetch(`${api}/report-runs/${encodeURIComponent(runId)}/export/modern`, {
    method: 'POST',
    headers,
    body: JSON.stringify({ ...payload, download: true }),
    credentials: 'same-origin',
    cache: 'no-store',
  });
  if (!response.ok) {
    const rawText = await response.text().catch(() => '');
    let msg = `现代导出失败（HTTP ${response.status}）`;
    if (rawText.trim()) {
      try {
        const parsed = JSON.parse(rawText) as {
          error?: { message?: string };
          message?: string;
          detail?: string;
        };
        msg = parsed.error?.message || parsed.message || parsed.detail || msg;
      } catch {
        // Keep HTTP fallback.
      }
    }
    throw Object.assign(new Error(msg), { status: response.status });
  }
  const blob = await response.blob();
  const disposition = response.headers.get('Content-Disposition') || '';
  const utf8Match = disposition.match(/filename\*=UTF-8''([^;]+)/i);
  const plainMatch = disposition.match(/filename="([^"]+)"/i);
  const filename = utf8Match
    ? decodeURIComponent(utf8Match[1])
    : plainMatch
      ? plainMatch[1]
      : `report.${payload.format}`;
  const engineUsed = response.headers.get('X-RWB-Export-Engine') || 'unknown';
  const sha256 = response.headers.get('X-RWB-Export-Sha256') || '';
  return { blob, filename, engineUsed, sha256 };
}

// --- AI-Assisted Versioned Template Packages (Word / PPT / Excel) ---

export type TemplatePackageFormat = 'docx' | 'pptx' | 'xlsx';

export interface TemplatePackageMeta {
  id: string;
  name: string;
  format: TemplatePackageFormat;
  template_filename: string;
  workflow_id: string;
  description: string;
  current_version: number;
  version_count: number;
  created_by: string;
  created_at: number;
  updated_at: number;
}

export interface PptxShapeOverflowIssue {
  shape_id: string;
  shape_name: string;
  overflow_risk: 'overflow' | 'warning' | 'none' | string;
  estimated_fill_ratio: number;
  estimated_lines: number;
  font_pt: number;
  box_pt: { width: number; height: number };
  text_preview: string;
}

export interface PptxSlideOverflowItem {
  slide_index: number;
  slide_part: string;
  overflow_risk: 'overflow' | 'warning' | 'none' | string;
  issues: PptxShapeOverflowIssue[];
}

export interface SlideOverflowCheck {
  slide_count: number;
  overflow_count: number;
  warning_count: number;
  passed: boolean;
  slides: PptxSlideOverflowItem[];
}

export interface ExcelFormulaCheck {
  formula_count: number;
  wind_formula_count: number;
  wind_honest_note: string;
}

export interface TemplatePackageDiffMetadata {
  template_changed: boolean;
  template_sha256_before: string;
  template_sha256_after: string;
  placeholders_added: string[];
  placeholders_removed: string[];
  placeholders_modified: string[];
  extraction_rules_changed: boolean;
  outline_unified_diff: string;
  slide_overflow_check?: SlideOverflowCheck;
  excel_formula_check?: ExcelFormulaCheck;
}

export interface TemplatePackageSnapshot {
  version: number;
  version_label: string;
  parent_version: number | null;
  rolled_back_from?: number | null;
  template_filename: string;
  template_sha256: string;
  placeholders_sha256: string;
  extraction_rules_sha256: string;
  slot_count: number;
  outline: string[];
  diff_metadata: TemplatePackageDiffMetadata;
  change_summary: string;
  actor_id: string;
  agent_id: string;
  created_at: number;
}

export interface TemplatePackageDetailResponse {
  package: TemplatePackageMeta;
  current_snapshot: TemplatePackageSnapshot;
  placeholders: {
    schema_version?: number;
    filename?: string;
    slot_count?: number;
    slots?: Record<string, PlaceholderSlotRule>;
  };
  extraction_rules: Record<string, unknown>;
  versions: TemplatePackageSnapshot[];
}

export interface TemplatePackageDiffResponse {
  package_id: string;
  version: number;
  against_version: number | null;
  diff: TemplatePackageDiffMetadata;
}

export interface CreateTemplatePackagePayload {
  name: string;
  format: TemplatePackageFormat;
  workflow_id?: string;
  description?: string;
  sections?: string[];
  sheets?: string[];
}

export interface AiEditTemplatePackageRequest {
  instruction?: string;
  agent_id?: string;
  model_override?: string;
  reasoning_effort?: ReasoningEffortLevel;
  operations?: Array<Record<string, unknown>>;
  placeholder_updates?: Record<string, Record<string, unknown>>;
  extraction_rule_updates?: Record<string, unknown>;
  change_summary?: string;
  dry_run?: boolean;
}

export interface AiEditTemplatePackageResponse {
  ok: boolean;
  status?: string;
  dry_run?: boolean;
  package_id?: string;
  from_version?: number;
  proposed_version?: number;
  change_summary?: string;
  handoff_prompt?: string;
  package?: TemplatePackageMeta;
  snapshot?: TemplatePackageSnapshot;
  diff?: TemplatePackageDiffMetadata;
  placeholders?: Record<string, unknown>;
  extraction_rules?: Record<string, unknown>;
  execution?: Record<string, unknown>;
}

export interface RollbackTemplatePackageResponse {
  ok: boolean;
  package: TemplatePackageMeta;
  snapshot: TemplatePackageSnapshot;
  rolled_back_to: number;
  diff: TemplatePackageDiffMetadata;
  placeholders: Record<string, unknown>;
  extraction_rules: Record<string, unknown>;
}

export function fetchTemplatePackages(
  api: string,
  options: { workflow_id?: string; format?: 'all' | TemplatePackageFormat } = {},
  signal?: AbortSignal,
): Promise<{ items: TemplatePackageMeta[]; total: number }> {
  const params = new URLSearchParams();
  if (options.workflow_id) params.set('workflow_id', options.workflow_id);
  if (options.format && options.format !== 'all') params.set('format', options.format);
  const qs = params.toString() ? `?${params.toString()}` : '';
  return reportRequest<{ items: TemplatePackageMeta[]; total: number }>(
    `${api}/report-template-packages${qs}`,
    { signal },
  );
}

export function createTemplatePackage(
  api: string,
  payload: CreateTemplatePackagePayload,
): Promise<{
  package: TemplatePackageMeta;
  snapshot: TemplatePackageSnapshot;
  placeholders: Record<string, unknown>;
  extraction_rules: Record<string, unknown>;
}> {
  return reportRequest(`${api}/report-template-packages`, {
    method: 'POST',
    headers: { 'X-Research-User-Action': '?1' },
    body: JSON.stringify(payload),
  });
}

export function uploadTemplatePackage(
  api: string,
  payload: { file: File; name: string; workflow_id?: string; description?: string },
): Promise<{
  package: TemplatePackageMeta;
  snapshot: TemplatePackageSnapshot;
  placeholders: Record<string, unknown>;
  extraction_rules: Record<string, unknown>;
}> {
  const form = new FormData();
  form.set('file', payload.file);
  form.set('name', payload.name);
  if (payload.workflow_id) form.set('workflow_id', payload.workflow_id);
  if (payload.description) form.set('description', payload.description);
  return reportRequest(`${api}/report-template-packages/upload`, {
    method: 'POST',
    headers: { 'X-Research-User-Action': '?1' },
    body: form,
  });
}

export function fetchTemplatePackageDetail(
  api: string,
  packageId: string,
  signal?: AbortSignal,
): Promise<TemplatePackageDetailResponse> {
  return reportRequest<TemplatePackageDetailResponse>(
    `${api}/report-template-packages/${encodeURIComponent(packageId)}`,
    { signal },
  );
}

export function fetchTemplatePackageVersions(
  api: string,
  packageId: string,
  signal?: AbortSignal,
): Promise<{ package_id: string; current_version: number; items: TemplatePackageSnapshot[] }> {
  return reportRequest(
    `${api}/report-template-packages/${encodeURIComponent(packageId)}/versions`,
    { signal },
  );
}

export function fetchTemplatePackageVersionDiff(
  api: string,
  packageId: string,
  version: number,
  againstVersion?: number | null,
  signal?: AbortSignal,
): Promise<TemplatePackageDiffResponse> {
  const qs = againstVersion != null ? `?against_version=${encodeURIComponent(String(againstVersion))}` : '';
  return reportRequest<TemplatePackageDiffResponse>(
    `${api}/report-template-packages/${encodeURIComponent(packageId)}/versions/${version}/diff${qs}`,
    { signal },
  );
}

export function getTemplatePackageDownloadUrl(
  api: string,
  packageId: string,
  version: number,
): string {
  return `${api}/report-template-packages/${encodeURIComponent(packageId)}/versions/${version}/download`;
}

export function aiEditTemplatePackage(
  api: string,
  packageId: string,
  payload: AiEditTemplatePackageRequest,
): Promise<AiEditTemplatePackageResponse> {
  return reportRequest<AiEditTemplatePackageResponse>(
    `${api}/report-template-packages/${encodeURIComponent(packageId)}/ai-edit`,
    {
      method: 'POST',
      headers: { 'X-Research-User-Action': '?1' },
      body: JSON.stringify(payload),
    },
  );
}

export function rollbackTemplatePackage(
  api: string,
  packageId: string,
  payload: { target_version: number; reason?: string },
): Promise<RollbackTemplatePackageResponse> {
  return reportRequest<RollbackTemplatePackageResponse>(
    `${api}/report-template-packages/${encodeURIComponent(packageId)}/rollback`,
    {
      method: 'POST',
      headers: { 'X-Research-User-Action': '?1' },
      body: JSON.stringify(payload),
    },
  );
}
