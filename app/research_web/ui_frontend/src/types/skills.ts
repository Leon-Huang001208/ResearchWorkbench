import type { WorkspaceNotice } from './common';

export type SkillsKindFilter =
  | 'skill'
  | 'connector'
  | 'plugin'
  | 'method'
  | 'workflow'
  | 'tool'
  | 'data';

export type SkillsViewFilter = 'library' | 'mine' | 'plans' | 'connections' | 'market';

export interface CapabilityWorkspaceEntry {
  id: string;
  kind: SkillsKindFilter;
  name: string;
  description: string;
  category: string;
  instituteGroup?: string;
  instituteGroupLabel?: string;
  instituteDivision?: string;
  skillScope?: 'shared' | 'dedicated';
  skillScopeLabel?: string;
  source: string;
  sourceKey: 'builtin' | 'mine';
  status: string;
  statusLabel: string;
  available: boolean;
  version?: string | number | null;
  formats?: string[];
  scenarios?: string[];
  inputs?: Array<{ name?: string; label?: string; type?: string; required?: boolean }>;
  tools?: string[];
  sampleParams?: Record<string, unknown>;
  dependencies?: string[];
  linkedCapabilities?: Array<{ id: string; name: string; source: 'required' | 'recommended' }>;
  reason?: string;
  toolId?: string;
  instructions?: string;
  builtin?: boolean;
  enabled?: boolean;
  hasDraft?: boolean;
  checksValid?: boolean;
  checksStatus?: string;
  checksIssues?: Array<{ code: string; message: string; path?: string }>;
  versions?: Array<{ version: number; current?: boolean }>;
  versionDetail?: Record<string, unknown> | null;
}

export interface DataCatalogCapabilityCard {
  id: string;
  name: string;
  category: string;
  description: string;
  toolId: string;
  sourceCount: number;
  callableSourceCount: number;
  fields: string[];
  markets: string[];
}

export interface DataCatalogSourceCard {
  id: string;
  name: string;
  family: string;
  sourceType: string;
  description: string;
  authType: string;
  markets: string[];
  fee?: string;
  integrationState: string;
  health: string;
  callable: boolean;
  codeExists: boolean;
  integrationCompleted: boolean;
  configured: boolean;
  allowed: boolean;
}

export interface AutomationPlanCard {
  id: string;
  name: string;
  enabled: boolean;
  targetKind: string;
  targetId: string;
  targetVersion?: string | number | null;
  nextRunAt?: string;
  lastRunId?: string;
  researchStatusLabel?: string;
  deliveryStatus?: string;
  scheduleLabel?: string;
}

export interface AutomationRunSummary {
  id: string;
  automationId?: string;
  name?: string;
  researchStatus: string;
  researchStatusLabel: string;
  deliveryStatus?: string;
  scheduledAt?: string;
  retryable?: boolean;
}

export interface MCPMarketplaceServerCard {
  registryId: string;
  name: string;
  title?: string;
  version: string;
  isLatest?: boolean;
  description?: string;
  installable: boolean;
  supportLabel: string;
  artifactStatus: string;
  stale?: boolean;
  packageFacts: string[];
}

export interface MCPInstallationSummary {
  id: string;
  registryId: string;
  serverName: string;
  serverVersion: string;
  runtimeStatus: string;
  active: boolean;
}

export interface MCPServerDialogModel {
  registryId: string;
  name: string;
  title?: string;
  version: string;
  status: string;
  isLatest?: boolean;
  stale?: boolean;
  failureCode?: string;
  description?: string;
  repository?: string;
  packageFacts: string[];
  remoteFacts: string[];
  supportReason: string;
  runtimeAvailable?: boolean;
  installStatus: 'not_installed' | 'installed';
  probeStatus: 'not_run' | 'ready' | 'failed';
  enableStatus: 'disabled' | 'enabled';
  authorizationStatus: 'not_authorized' | 'authorized';
  installationId?: string;
  selectedTarget?: string;
  targets: Array<{ value: string; kind: 'local' | 'remote'; title: string; subtitle: string; disabled?: boolean }>;
  busy?: string;
  error?: string;
  preview?: {
    targetKind: 'local' | 'remote';
    source: string;
    version: string;
    summarySha256: string;
    argv: string[];
    installArgv: string[];
    artifacts: Array<{ name: string; filename?: string; version?: string; sha256?: string; integrity?: string; sizeLabel: string }>;
    environmentVars: Array<{ name: string; description?: string; isSecret?: boolean }>;
  } | null;
  tools?: Array<{
    name: string;
    description?: string;
    schemaSha256?: string;
    riskTier: 'read_only' | 'private_data' | 'external_write_high_risk';
    allowUnattended?: boolean;
    authorized?: boolean;
  }>;
  canAuthorizeSession?: boolean;
}

export interface CapabilityEditorDraftModel {
  id?: string;
  kind: 'skill' | 'workflow';
  name: string;
  slug: string;
  category: string;
  description: string;
  scenariosText: string;
  dependenciesText: string;
  methodRequiredText: string;
  methodRecommendedText: string;
  methodExcludedText: string;
  defaultFormats: string[];
  requiredTools: string[];
  instructions: string;
  inputs: Array<{ name: string; label: string; type: string; required: boolean }>;
  steps: Array<{
    clientKey: string;
    type: string;
    title: string;
    instruction: string;
    skillId: string;
    tools: string[];
  }>;
  files: Array<{ path: string; content?: string; sha256?: string; reviewed?: boolean }>;
  announcement?: string;
}

export interface SkillsWorkspacePropsContract {
  routeMode: 'skills' | 'automations';
  kind: SkillsKindFilter;
  view: SkillsViewFilter;
  context?: string;
  title: string;
  subtitle?: string;
  notices?: WorkspaceNotice[];
  loading?: boolean;
  busy?: boolean;
  error?: string | null;
  message?: string | null;
  formMode?: '' | 'editor' | 'conversation' | 'copy' | 'manage';
  filters: {
    source: string;
    group?: string;
    category: string;
    status: string;
    query: string;
    dataView?: 'capabilities' | 'sources';
    dataMarket?: string;
    dataStatus?: string;
    dataAuth?: string;
  };
  categories?: string[];
  entries: CapabilityWorkspaceEntry[];
  catalogEntries?: CapabilityWorkspaceEntry[];
  tools?: Array<{
    id: string;
    name: string;
    description?: string;
    selectable?: boolean;
    source?: string;
    domain?: string;
    capability?: string;
    availability?: string;
    executionSurface?: string;
    parameters?: Record<string, unknown>;
    businessFields?: string[];
    dataSources?: string[];
    publicSources?: string[];
    credentialSources?: string[];
    sourceBindings?: Array<{
      sourceId: string;
      sourceName: string;
      priority: number;
      datasets: string[];
      implemented: boolean;
      callable: boolean;
      isPrimary: boolean;
      health: string;
      fee: string;
    }>;
    lastRun?: {
      toolName: string;
      lastSource: string;
      lastStatus: string;
      lastLatencyMs: number;
      lastCacheHit: boolean;
      lastRowCount: number;
      lastAt: string;
      lastErrorCode: string;
    } | null;
    doc?: {
      summary: string;
      overview: string;
      parameters: Array<{
        name: string;
        type: string;
        required: string;
        constraint: string;
        description: string;
      }>;
      returns: Array<{
        name: string;
        type: string;
        unit: string;
        description: string;
      }>;
      providers: Array<{
        priority: string;
        sourceId: string;
        credential: string;
        coverage: string;
        fields: string;
        limitations: string;
      }>;
      example: string;
    } | null;
  }>;
  dataCatalog?: {
    summary: {
      capabilities: number;
      sources: number;
      callableSources: number;
      needsConfiguration: number;
      unavailable: number;
    };
    capabilities: DataCatalogCapabilityCard[];
    sources: DataCatalogSourceCard[];
    categories: string[];
    markets: string[];
  } | null;
  connections?: Array<{
    id: string;
    name: string;
    description?: string;
    statusLabel: string;
    live?: boolean;
    tools?: Array<{ id: string; name: string }>;
  }>;
  probe?: {
    sourceId: string;
    health: string;
    healthLabel: string;
    durationMs?: number | null;
    failureCode?: string;
  } | null;
  automations?: AutomationPlanCard[];
  automationRuns?: AutomationRunSummary[];
  reportWorkflows?: Array<{ id: string; name: string; currentVersion?: number; nextRunAt?: string }>;
  automationTargets?: Array<{ value: string; label: string }>;
  deliveryChannels?: Array<{ id: string; name: string; kind: string; enabled: boolean }>;
  automationFormOpen?: boolean;
  mcpMarketplace?: {
    registries: Array<{ id: string; name: string; official?: boolean }>;
    selectedRegistryId: string;
    query: string;
    loading?: boolean;
    syncing?: boolean;
    error?: string;
    stale?: boolean;
    failureCode?: string;
    fetchedAt?: string;
    count?: number;
    runtimeAvailable?: boolean | null;
    runtimeError?: string;
    items: MCPMarketplaceServerCard[];
    installations: MCPInstallationSummary[];
    approvals: Array<{ id: string; toolName: string; installationId: string; version: string }>;
    approvalBusyId?: string;
    publisher?: {
      source: string;
      error?: string;
      busy?: boolean;
      result?: {
        valid: boolean;
        sha256?: string;
        canonicalJson?: string;
        validateCmd?: string;
        publishCmd?: string;
        executed?: boolean;
        issues?: Array<{ path: string; message: string }>;
      } | null;
    };
  } | null;
  previewDialog?: CapabilityWorkspaceEntry | null;
  mcpServerDialog?: MCPServerDialogModel | null;
  editorDraft?: CapabilityEditorDraftModel | null;
  creationDraft?: { kind: 'skill' | 'workflow'; goal: string } | null;
  copyDraft?: { id: string; sourceName: string; name: string; slug: string } | null;
  manageDetail?: {
    kind: 'capability' | 'tool' | 'data_capability' | 'data_source';
    id: string;
    title: string;
    subtitle?: string;
    description?: string;
    raw?: Record<string, unknown>;
  } | null;
  pluginHostMounted?: boolean;
  onRefresh?: () => void;
  onKindChange?: (kind: SkillsKindFilter) => void;
  onViewChange?: (view: SkillsViewFilter) => void;
  onFilterChange?: (patch: Partial<SkillsWorkspacePropsContract['filters']>) => void;
  onPreviewEntry?: (entry: CapabilityWorkspaceEntry) => void;
  onClosePreview?: () => void;
  onUseEntry?: (entry: CapabilityWorkspaceEntry) => void;
  onManageEntry?: (id: string) => void;
  onCreateCapability?: (mode: 'conversation' | 'manual') => void;
  onImportCapabilityFile?: (file: File) => void;
  onCancelForm?: () => void;
  onSaveEditorDraft?: (draft: CapabilityEditorDraftModel) => void;
  onEditorAction?: (action: string, payload?: Record<string, unknown>) => void;
  onSubmitCreation?: (goal: string) => void;
  onSubmitCopy?: (payload: { name: string; slug: string }) => void;
  onCapabilityAction?: (id: string, action: 'enable' | 'disable' | 'check' | 'publish' | 'edit' | 'copy') => void;
  onProbeSource?: (sourceId: string) => void;
  onOpenAutomationForm?: (open: boolean) => void;
  onSaveAutomation?: (values: Record<string, unknown>) => void;
  onAutomationAction?: (id: string, action: 'run' | 'enable' | 'disable' | 'delete' | 'retry-run' | 'migrate-legacy') => void;
  onSaveDeliveryChannel?: (values: Record<string, string>) => void;
  onMCPAction?: (action: string, payload?: Record<string, unknown>) => void;
  onOpenMCPServer?: (identity: { registryId: string; serverName: string; serverVersion: string }) => void;
  onCloseMCPServer?: () => void;
  onMCPInstallAction?: (action: string, payload?: Record<string, unknown>) => void;
  onMCPToolPolicySubmit?: (toolName: string, payload: { riskTier: string; allowUnattended: boolean }) => void;
  onMCPPublisherAction?: (action: 'validate' | 'preview', source: string) => void;
}
