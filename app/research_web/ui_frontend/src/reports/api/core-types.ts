import type { SmartUpdateSummary } from './templates';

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
  webhook?: { host: string; id: string } | null;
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

export type OfficeHandle = {
  getFile(): Promise<File>;
  createWritable(): Promise<{
    write(blob: Blob): Promise<void>;
    close(): Promise<void>;
    abort(): Promise<void>;
  }>;
};
