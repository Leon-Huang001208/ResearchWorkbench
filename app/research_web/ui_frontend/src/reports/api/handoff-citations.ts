import type { ReportSpaceType } from './collaboration';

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
