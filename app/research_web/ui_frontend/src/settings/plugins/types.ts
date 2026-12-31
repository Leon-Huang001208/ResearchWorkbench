import type { Dispatch, MutableRefObject, SetStateAction } from 'react';

export type PluginScope = 'shared' | 'personal';

export interface PluginWorkspaceUser {
  id?: string;
  username?: string;
  role?: string;
  primary?: boolean;
}

export interface PluginComponentIssue {
  code: string;
  message: string;
}

export interface PluginComponentSelection {
  package_index?: number | null;
  remote_index?: number | null;
  server_version?: string;
}

export interface PluginCredentialSupport {
  resource: string;
  slot: string;
}

export interface PluginComponent {
  kind: string;
  key: string;
  support?: string;
  ready?: boolean;
  reason?: string;
  sandbox_available?: boolean;
  selection?: PluginComponentSelection | null;
  credential_support?: PluginCredentialSupport | null;
  issues?: PluginComponentIssue[];
}

export interface PluginFileEntry {
  path: string;
  bytes?: number | string | null;
  sha256: string;
}

export interface PluginItem {
  digest: string;
  name: string;
  version: string;
  enabled?: boolean;
  approved_for_sessions?: boolean;
  state?: string;
  review?: Record<string, unknown> | null;
  permissions?: string[];
  components?: PluginComponent[];
  file_inventory?: PluginFileEntry[];
}

export interface PluginSessionItem {
  id: string;
  title?: string;
}

export interface PluginPendingReview {
  id: string;
  owner: string;
  component: string;
  snapshot: unknown;
}

export interface PluginMcpTool {
  name: string;
  description?: string;
  schema_sha256?: string;
  risk_tier?: string;
}

export interface PluginMcpPreview {
  confirmation_token?: string;
  plan?: {
    environment_names?: string[];
    [key: string]: unknown;
  };
  [key: string]: unknown;
}

export interface PluginMcpSnapshot {
  fingerprint?: unknown;
  capabilities?: {
    tools?: PluginMcpTool[];
  };
  [key: string]: unknown;
}

export interface PluginMcpApproval {
  id: string;
  session_id: string;
  tool_name: string;
  version: string;
  status: string;
}

export interface PluginMcpCredentialStatus {
  configured?: boolean;
  resource?: string;
  slot?: string;
}

export interface PluginMcpEvaluationEntry {
  subject: string;
  query: string;
  tool_name: string;
  arguments?: unknown;
  credits: number;
}

export interface PluginMcpEvaluationPreview {
  cutoff: string;
  calls: number;
  max_credits: number;
  catalog_sha256?: string;
  entries: PluginMcpEvaluationEntry[];
}

export interface PluginMcpBudget {
  id: string;
  session_id: string;
  [key: string]: unknown;
}

export interface PluginsSettingsTabProps {
  currentAccount?: PluginWorkspaceUser | null;
  fetcher?: typeof fetch;
  logger?: (event: string, payload?: Record<string, unknown>) => void;
}

export interface McpScopedState {
  mcpKey: string;
  mcpPreview: PluginMcpPreview | null;
  mcpSnapshot: PluginMcpSnapshot | null;
  mcpApprovals: PluginMcpApproval[];
  approvalSessionId: string;
  mcpCredential: PluginMcpCredentialStatus | null;
  mcpCandidate: { status?: string } | null;
  mcpEvaluationPreview: PluginMcpEvaluationPreview | null;
  mcpEvaluationCutoff: string;
  mcpBudget: PluginMcpBudget | null;
}

export interface PluginWorkspaceContext {
  scope: PluginScope;
  selectedDigest: string;
  mcpKey: string;
  approvalSessionId: string;
  items: PluginItem[];
  runtimeItems: PluginItem[];
  sessions: PluginSessionItem[];
  mcpApprovals: PluginMcpApproval[];
}

export type RequestJsonFn = (
  path: string,
  method?: string,
  body?: unknown,
  externalSignal?: AbortSignal,
) => Promise<Record<string, unknown>>;

export type RunOperationFn = (
  task: () => Promise<void>,
  options?: {
    reloadAfter?: boolean;
    clearMessage?: boolean;
    allowConcurrentAbort?: boolean;
    readOnly?: boolean;
  },
) => Promise<void>;

export interface PluginMcpActionsInput {
  isServerMode: boolean;
  selectedMCP: PluginComponent | null;
  scopedMcp: McpScopedState;
  riskDrafts: Record<string, string>;
  setRiskDrafts: Dispatch<SetStateAction<Record<string, string>>>;
  toolSessionDrafts: Record<string, string>;
  setToolSessionDrafts: Dispatch<SetStateAction<Record<string, string>>>;
  evalSessionId: string | null;
  setEvalSessionId: Dispatch<SetStateAction<string | null>>;
  evalConfirmed: boolean;
  setEvalConfirmed: Dispatch<SetStateAction<boolean>>;
  setMcpState: Dispatch<SetStateAction<McpScopedState>>;
  setMessage: Dispatch<SetStateAction<string>>;
  unmountedRef: MutableRefObject<boolean>;
  epochRef: MutableRefObject<number>;
  busyRef: MutableRefObject<boolean>;
  contextRef: MutableRefObject<PluginWorkspaceContext>;
  requestJson: RequestJsonFn;
  runOperation: RunOperationFn;
  logEvent: (eventName: string, payload?: Record<string, unknown>) => void;
}

export const EMPTY_MCP_STATE: McpScopedState = {
  mcpKey: '',
  mcpPreview: null,
  mcpSnapshot: null,
  mcpApprovals: [],
  approvalSessionId: '',
  mcpCredential: null,
  mcpCandidate: null,
  mcpEvaluationPreview: null,
  mcpEvaluationCutoff: '',
  mcpBudget: null,
};

export const PLUGIN_SUPPORT_LABELS: Record<string, string> = {
  supported: '支持',
  limited: '有限支持',
  unsupported: '不支持',
};

export const PLUGIN_REASON_LABELS: Record<string, string> = {
  mcp_offline_python_sandbox_required:
    '仅支持 macOS 离线 Python MCP；禁网络、子进程与供应商凭据，需独立沙箱权限审核',
  mcp_managed_local_process_isolation_required:
    '受管本地 MCP 缺少操作系统进程隔离，保持停用；可使用固定远程端点',
  review_required: '等待本版本权限审核',
  native_discovery_pending: '等待 DSH 确认发现原生能力',
  native_preview_confirmation_required: '等待原生安装预览与确认',
  native_tool_session_authorization_required: '实际工具仍需当前会话授权',
  native_validation_failed: '未通过现有能力校验',
  component_path_missing: '声明的组件路径不存在',
  component_declaration_unsupported: '组件声明格式尚未适配',
  host_hook_scripts_require_os_sandbox_and_event_review: '当前宿主 Hook 尚未适配，保持停用',
  hook_semantics_unsupported: '此 Hook 事件或行为尚未适配',
  os_sandbox_unavailable: '当前平台缺少操作系统沙箱，保持停用',
  macos_seatbelt_shell_builtins_only: 'macOS 沙箱 Shell 子集，禁网络与外部进程',
  host_specific_extension: '宿主专用扩展尚未适配',
  host_execution_or_configuration_unsupported: '宿主执行或配置变更尚未适配',
  native_registry_selection_required: '需要映射到原生固定版本 Registry 安装',
  plugin_instruction_semantics_unsupported: '指令含未适配的宿主权限或执行语法',
};

export const SCOPE_OPTIONS = [
  { value: 'shared', label: '管理员共享' },
  { value: 'personal', label: '个人' },
] as const;

export const RISK_TIER_OPTIONS: ReadonlyArray<readonly [string, string]> = [
  ['read_only', 'read_only'],
  ['private_data', 'private_data'],
  ['external_write_high_risk', 'external_write_high_risk'],
];

export const MAX_ZIP_BYTES = 10 * 1024 * 1024;
export const REQUEST_TIMEOUT_MS = 180_000;
