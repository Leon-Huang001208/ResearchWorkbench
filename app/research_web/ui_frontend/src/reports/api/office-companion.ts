import type { Period } from './core-types';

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
