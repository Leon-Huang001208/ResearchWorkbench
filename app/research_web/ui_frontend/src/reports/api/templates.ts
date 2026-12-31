import type { TemplateDimension } from '../../report-editor-api';

export type TemplateScope = 'full' | 'section' | 'block';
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
