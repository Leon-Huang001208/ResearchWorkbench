export type InstituteSection =
  | 'dashboard'
  | 'decisions'
  | 'chat'
  | 'tasks'
  | 'routines'
  | 'artifacts'
  | 'agents'
  | 'skills'
  | 'connectors'
  | 'audit';

export type InstituteOpsSection =
  | 'tasks'
  | 'decisions'
  | 'skills'
  | 'connectors'
  | 'routines'
  | 'artifacts'
  | 'audit';

export type InstituteAgentStatus = 'active' | 'paused' | 'error' | 'idle';
export type InstituteTaskStatus = 'done' | 'in_progress' | 'open' | 'blocked' | 'cancelled';
export type InstituteTaskPriority = 'high' | 'medium' | 'low';
export type InstituteDecisionStatus = 'pending' | 'approved' | 'revised' | 'rejected';
export type InstituteDecisionAction = 'approve' | 'revise' | 'reject';
export type InstituteSkillScope = 'shared' | 'agent_specific';

export interface InstituteAgent {
  id: string;
  name: string;
  role_title: string;
  division: string;
  parent_id: string | null;
  status: InstituteAgentStatus | string;
  built_in: boolean;
  runtime: string;
  avatar_tone: string;
  bio: string;
  skill_ids: string[];
  connector_ids: string[];
  last_run_summary: string;
  last_run_at: string | null;
  recent_task_code: string | null;
  active_task_count: number;
}

export interface InstituteTask {
  id: string;
  code: string;
  title: string;
  description: string;
  status: InstituteTaskStatus | string;
  priority: InstituteTaskPriority | string;
  agent_id: string;
  agent_name: string;
  symbol: string | null;
  drill_href: string | null;
  created_at: string;
  updated_at: string;
}

export interface InstituteMessageMetric {
  label: string;
  value: string | number;
  tone?: string;
}

export interface InstituteMessageMeta {
  metrics?: InstituteMessageMetric[] | Record<string, string | number | null>;
  drill_href?: string | null;
  drill_label?: string | null;
  symbol?: string | null;
  task_code?: string | null;
  task_id?: string | null;
  source?: string | null;
  [key: string]: unknown;
}

export interface InstituteMessage {
  id: string;
  agent_id: string;
  role: 'user' | 'assistant' | 'system' | string;
  content: string;
  created_at: string;
  meta?: InstituteMessageMeta | null;
}

export interface InstituteDecision {
  id: string;
  code: string;
  title: string;
  summary: string;
  category: string;
  proposer_agent_id: string;
  proposer_name: string;
  status: InstituteDecisionStatus | string;
  evidence_metrics?:
    | Record<string, string | number | null>
    | Array<{ label: string; value: string | number; tone?: string }>
    | null;
  drill_href: string | null;
  created_at: string;
  resolved_at: string | null;
  resolution_note: string | null;
}

export interface InstituteSkillChange {
  version: string;
  date: string;
  summary: string;
}

export interface InstituteSkill {
  id: string;
  name: string;
  scope: InstituteSkillScope | string;
  category: string;
  version: string;
  description: string;
  owner_agent_ids: string[];
  updated_at: string;
  changelog: InstituteSkillChange[];
}

export interface InstituteConnector {
  id: string;
  name: string;
  kind: string;
  status: string;
  endpoint_label: string;
  coverage: string;
  detail: string;
}

export interface InstituteRoutine {
  id: string;
  name: string;
  schedule: string;
  agent_id: string;
  agent_name: string;
  enabled: boolean;
  last_run_at: string | null;
  last_status: string;
  description: string;
}

export interface InstituteArtifact {
  id: string;
  title: string;
  kind: string;
  agent_id: string;
  agent_name: string;
  symbol: string | null;
  verdict: string;
  drill_href: string | null;
  updated_at: string;
  summary: string;
}

export interface InstituteAuditLog {
  id: string;
  actor: string;
  action: string;
  target: string;
  detail: string;
  created_at: string;
}

export interface InstituteDashboardKpis {
  agents_enabled: number;
  agents_running: number;
  agents_paused: number;
  agents_error: number;
  tasks_in_progress: number;
  tasks_open: number;
  tasks_blocked: number;
  month_spend_cny: number;
  budget_cap_cny: number;
  pending_approvals: number;
}

export interface InstituteRecentAgentRun {
  agent_id: string;
  agent_name: string;
  role_title: string;
  task_code: string;
  task_title: string;
  status: string;
  finished_at: string | null;
}

export interface InstituteRunActivityDay {
  date: string;
  runs: number;
  succeeded: number;
  failed: number;
}

export interface InstituteTasksByStatus {
  done: number;
  in_progress: number;
  open: number;
  blocked: number;
  cancelled: number;
}

export interface InstituteSuccessRatePoint {
  date: string;
  rate_pct: number;
}

export interface InstituteSuccessRate14d {
  rate_pct: number;
  total_runs: number;
  succeeded: number;
  series: InstituteSuccessRatePoint[];
}

export interface InstituteDashboardData {
  kpis: InstituteDashboardKpis;
  recent_agent_runs: InstituteRecentAgentRun[];
  run_activity_14d: InstituteRunActivityDay[];
  tasks_by_status: InstituteTasksByStatus;
  success_rate_14d: InstituteSuccessRate14d;
}

export interface InstituteWorkspacePayload {
  ok: boolean;
  live_execution_enabled: number;
  updated_at: string;
  workspace_name: string;
  dashboard: InstituteDashboardData;
  agents: InstituteAgent[];
  tasks: InstituteTask[];
  decisions: InstituteDecision[];
  skills: InstituteSkill[];
  connectors: InstituteConnector[];
  routines: InstituteRoutine[];
  artifacts: InstituteArtifact[];
  audit_logs: InstituteAuditLog[];
}

export interface CreateAgentPayload {
  name: string;
  role_title: string;
  division: string;
  parent_id?: string | null;
  bio?: string;
  runtime?: string;
  avatar_tone?: string;
  skill_ids?: string[];
  connector_ids?: string[];
}

export interface UpdateAgentPayload {
  status?: 'active' | 'paused' | 'error' | 'idle';
  role_title?: string;
  division?: string;
  parent_id?: string | null;
  bio?: string;
  skill_ids?: string[];
  connector_ids?: string[];
}

export interface CreateTaskPayload {
  title: string;
  description?: string;
  agent_id: string;
  priority?: 'high' | 'medium' | 'low';
  symbol?: string;
  drill_href?: string;
}

export interface UpdateTaskPayload {
  status?: 'done' | 'in_progress' | 'open' | 'blocked' | 'cancelled';
  agent_id?: string;
  priority?: string;
  title?: string;
}

export interface SaveSkillPayload {
  id?: string;
  name: string;
  scope: 'shared' | 'agent_specific';
  category: string;
  description: string;
  owner_agent_ids?: string[];
  change_summary?: string;
}

export interface SendMessagePayload {
  content: string;
  create_task?: boolean;
  symbol?: string;
}

export interface ResolveDecisionPayload {
  decision: InstituteDecisionAction;
  note?: string;
}

export interface AgentMessagesResponse {
  ok: boolean;
  agent_id: string;
  messages: InstituteMessage[];
}

export interface SendMessageResponse {
  ok: boolean;
  user_message: InstituteMessage;
  assistant_message: InstituteMessage;
  created_task?: InstituteTask | null;
}

export interface InstituteOrgViewProps {
  agents: InstituteAgent[];
  skills: InstituteSkill[];
  connectors: InstituteConnector[];
  onOpenChat: (agentId: string) => void;
  onCreateAgent: (payload: CreateAgentPayload) => Promise<void>;
  onUpdateAgent: (agentId: string, payload: UpdateAgentPayload) => Promise<void>;
  busy?: boolean;
}

export interface InstituteOpsViewsProps {
  section: InstituteOpsSection;
  data: InstituteWorkspacePayload;
  onOpenChat: (agentId: string) => void;
  onCreateTask: (payload: CreateTaskPayload) => Promise<void>;
  onUpdateTask: (taskId: string, payload: UpdateTaskPayload) => Promise<void>;
  onResolveDecision: (
    decisionId: string,
    decision: InstituteDecisionAction,
    note?: string,
  ) => Promise<void>;
  onSaveSkill: (payload: SaveSkillPayload) => Promise<void>;
  onToggleRoutine: (routineId: string, enabled: boolean) => Promise<void>;
  busy?: boolean;
}
