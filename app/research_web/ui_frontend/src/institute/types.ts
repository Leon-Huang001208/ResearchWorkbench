export type InstituteSection =
  | 'dashboard'
  | 'decisions'
  | 'status'
  | 'chat'
  | 'tasks'
  | 'projects'
  | 'routines'
  | 'artifacts'
  | 'cases'
  | 'goals'
  | 'agents'
  | 'org'
  | 'skills'
  | 'connectors'
  | 'audit';

export interface PaperclipStatusPayload {
  ok: boolean;
  running: boolean;
  upstream_url: string;
  version: string | null;
  deployment_mode: string | null;
  company_prefix: string | null;
  company_id: string | null;
  company_name: string | null;
  agents_count: number;
  detail: string;
  actions?: {
    start?: Record<string, unknown>;
    seed?: Record<string, unknown>;
  };
}

export type InstituteOpsSection =
  | 'status'
  | 'tasks'
  | 'projects'
  | 'routines'
  | 'artifacts'
  | 'cases'
  | 'goals'
  | 'decisions'
  | 'skills'
  | 'connectors'
  | 'audit';

export type InstituteAgentStatus = 'active' | 'paused' | 'error' | 'idle';
export type InstituteTaskStatus = 'done' | 'in_progress' | 'open' | 'blocked' | 'cancelled';
export type InstituteTaskPriority = 'high' | 'medium' | 'low';
export type InstituteDecisionStatus = 'pending' | 'approved' | 'revised' | 'rejected';
export type InstituteDecisionAction = 'approve' | 'revise' | 'reject';
export type InstituteSkillScope = 'shared' | 'agent_specific';
export type InstituteProjectStatus = 'active' | 'paused' | 'completed';
export type InstituteGoalStatus = 'on_track' | 'at_risk' | 'achieved' | 'paused';
export type InstituteCaseVerdict = 'validated' | 'rejected' | 'observing';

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
  system_prompt?: string;
  model_id?: string;
  budget_limit_cny?: number;
  spend_cny?: number;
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
  project_id?: string | null;
  goal_id?: string | null;
  created_at: string;
  updated_at: string;
}

export interface InstituteRun {
  id: string;
  agent_id: string;
  agent_name: string;
  task_id?: string | null;
  task_code?: string | null;
  trigger: string;
  status: string;
  engine_mode: string;
  model_label: string;
  duration_ms: number;
  tokens_est: number;
  cost_cny: number;
  summary: string;
  output_excerpt?: string | null;
  started_at: string;
  finished_at: string | null;
}

export interface InstituteTaskComment {
  id: string;
  task_id: string;
  author_type: 'user' | 'agent' | 'system' | string;
  author_id: string;
  author_name: string;
  content: string;
  run_id?: string | null;
  created_at: string;
}

export interface InstituteTaskDetailPayload {
  ok: boolean;
  task: InstituteTask;
  comments: InstituteTaskComment[];
  runs: InstituteRun[];
}

export interface InstituteProject {
  id: string;
  code: string;
  name: string;
  description: string;
  status: InstituteProjectStatus | string;
  lead_agent_id: string | null;
  lead_agent_name: string;
  goal_id?: string | null;
  progress_pct: number;
  target_date: string | null;
  task_count: number;
  done_task_count: number;
  updated_at: string;
}

export interface InstituteGoal {
  id: string;
  code: string;
  title: string;
  description: string;
  parent_id: string | null;
  status: InstituteGoalStatus | string;
  owner_agent_id: string | null;
  owner_agent_name: string;
  progress_pct: number;
  target_metric: string;
  updated_at: string;
}

export interface InstituteCase {
  id: string;
  code: string;
  title: string;
  event_date: string;
  symbol: string | null;
  market_regime: string;
  verdict: InstituteCaseVerdict | string;
  summary: string;
  lesson: string;
  agent_id: string | null;
  agent_name: string;
  drill_href: string | null;
  created_at: string;
}

export interface InstituteSmokeCheck {
  id: string;
  name: string;
  status: string;
  detail: string;
  duration_ms: number;
}

export interface InstituteSmokeStatus {
  status: 'idle' | 'passed' | 'degraded' | 'failed' | string;
  passed_count: number;
  total_count: number;
  duration_ms: number;
  ran_at: string | null;
  checks: InstituteSmokeCheck[];
}

export interface InstituteSystemStatus {
  live_execution_enabled: number;
  llm_runtime_mode: string;
  llm_model_label: string;
  workdisk_ready: boolean;
  workdisk_table_count: number;
  paperclip_bridge_status: string;
  agent_active_count: number;
  runs_24h: number;
  avg_run_ms: number;
}

export interface InstituteModelOption {
  id: string;
  label: string;
  provider: string;
  ready: boolean;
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
  engine_mode?: string | null;
  model_label?: string | null;
  duration_ms?: number | null;
  fallback_reason?: string | null;
  [key: string]: unknown;
}

export interface InstituteMessage {
  id: string;
  agent_id: string;
  role: 'user' | 'assistant' | 'system' | string;
  content: string;
  created_at: string;
  feedback?: 'up' | 'down' | '';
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
  task_id?: string | null;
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
  projects: InstituteProject[];
  goals: InstituteGoal[];
  cases: InstituteCase[];
  recent_runs: InstituteRun[];
  smoke_status: InstituteSmokeStatus;
  system_status: InstituteSystemStatus;
  available_models: InstituteModelOption[];
}

export interface CreateAgentPayload {
  name: string;
  role_title: string;
  division: string;
  parent_id?: string | null;
  bio?: string;
  runtime?: string;
  avatar_tone?: string;
  system_prompt?: string;
  model_id?: string;
  budget_limit_cny?: number;
  skill_ids?: string[];
  connector_ids?: string[];
}

export interface UpdateAgentPayload {
  status?: 'active' | 'paused' | 'error' | 'idle';
  role_title?: string;
  division?: string;
  parent_id?: string | null;
  bio?: string;
  runtime?: string;
  system_prompt?: string;
  model_id?: string;
  budget_limit_cny?: number;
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
  project_id?: string | null;
  goal_id?: string | null;
}

export interface UpdateTaskPayload {
  status?: 'done' | 'in_progress' | 'open' | 'blocked' | 'cancelled';
  agent_id?: string;
  priority?: string;
  title?: string;
  description?: string;
  symbol?: string | null;
  project_id?: string | null;
  goal_id?: string | null;
}

export interface PostTaskCommentPayload {
  content: string;
  trigger_run?: boolean;
}

export interface RunTaskPayload {
  instruction?: string;
}

export interface CreateProjectPayload {
  name: string;
  description?: string;
  lead_agent_id?: string | null;
  goal_id?: string | null;
  target_date?: string | null;
}

export interface UpdateProjectPayload {
  status?: InstituteProjectStatus | string;
  progress_pct?: number;
  name?: string;
  description?: string;
  lead_agent_id?: string | null;
  goal_id?: string | null;
  target_date?: string | null;
}

export interface CreateGoalPayload {
  title: string;
  description?: string;
  parent_id?: string | null;
  owner_agent_id?: string | null;
  target_metric?: string;
  progress_pct?: number;
}

export interface UpdateGoalPayload {
  status?: InstituteGoalStatus | string;
  progress_pct?: number;
  title?: string;
  description?: string;
  target_metric?: string;
  owner_agent_id?: string | null;
}

export interface CreateCasePayload {
  title: string;
  event_date: string;
  symbol?: string;
  market_regime?: string;
  verdict?: InstituteCaseVerdict | string;
  summary: string;
  lesson?: string;
  agent_id?: string | null;
  drill_href?: string;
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

export interface MessageFeedbackPayload {
  feedback: 'up' | 'down' | 'clear';
}

export interface MessageToTaskPayload {
  title?: string;
  priority?: InstituteTaskPriority | string;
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

export interface TaskDetailModalProps {
  taskId: string | null;
  open: boolean;
  onClose: () => void;
  agents: InstituteAgent[];
  projects: InstituteProject[];
  goals: InstituteGoal[];
  onTaskMutated: () => Promise<void>;
  onOpenChat: (agentId: string) => void;
}

export interface InstituteOrgViewProps {
  agents: InstituteAgent[];
  skills: InstituteSkill[];
  connectors: InstituteConnector[];
  runs: InstituteRun[];
  availableModels: InstituteModelOption[];
  initialAgentId?: string | null;
  onClearInitialAgent?: () => void;
  onOpenChat: (agentId: string) => void;
  onOpenTask: (taskId: string) => void;
  onCreateAgent: (payload: CreateAgentPayload) => Promise<void>;
  onUpdateAgent: (agentId: string, payload: UpdateAgentPayload) => Promise<void>;
  busy?: boolean;
}

export interface InstituteOpsViewsProps {
  section: InstituteOpsSection;
  data: InstituteWorkspacePayload;
  onOpenChat: (agentId: string) => void;
  onOpenTask: (taskId: string) => void;
  onCreateTask: (payload: CreateTaskPayload) => Promise<void>;
  onUpdateTask: (taskId: string, payload: UpdateTaskPayload) => Promise<void>;
  onRunTask: (taskId: string) => Promise<void>;
  onResolveDecision: (
    decisionId: string,
    decision: InstituteDecisionAction,
    note?: string,
  ) => Promise<void>;
  onSaveSkill: (payload: SaveSkillPayload) => Promise<void>;
  onToggleRoutine: (routineId: string, enabled: boolean) => Promise<void>;
  onCreateProject: (payload: CreateProjectPayload) => Promise<void>;
  onUpdateProject: (projectId: string, payload: UpdateProjectPayload) => Promise<void>;
  onCreateGoal: (payload: CreateGoalPayload) => Promise<void>;
  onUpdateGoal: (goalId: string, payload: UpdateGoalPayload) => Promise<void>;
  onCreateCase: (payload: CreateCasePayload) => Promise<void>;
  onRunSmoke: () => Promise<void>;
  smokeRunning?: boolean;
  busy?: boolean;
}
