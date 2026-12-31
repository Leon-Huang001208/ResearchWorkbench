import type { Period } from './core-types';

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
