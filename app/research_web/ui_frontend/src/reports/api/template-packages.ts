import type { PlaceholderSlotRule, ReasoningEffortLevel } from './placeholders';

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
