export type ExternalAgentKind =
  | 'local_cli'
  | 'desktop_app'
  | 'webhook'
  | 'openai_compatible'
  | 'mcp';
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

export interface SharedHarnessRawItem {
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

export interface SharedHarnessesResponse {
  items?: SharedHarnessRawItem[];
  default_agent_id?: string;
  workflow_default_agent_id?: string;
  effective_default_agent_id?: string;
  preference?: { harness_id?: string; model?: string };
}
