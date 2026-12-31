import type { WorkspaceNotice, WorkspaceOption } from './common';
import type { AccountGovernancePermissions } from './governance';
import type { AutomationPlanCard } from './skills';

export interface ResearchBotItemModel {
  id: string;
  name: string;
  enabled: boolean;
  definitionVersion: number;
  avatar: string;
  color: string;
  objective: string;
  keywords: string[];
  watchlist: string[];
  intervalMinutes: number;
  nextRunAt?: string;
  modelProvider: string;
  modelId: string;
  skillsCount: number;
  latestRun?: {
    statusLabel: string;
    summary?: string;
    failureCode?: string;
    botResult?: {
      headline: string;
      judgment: string;
      signal: string;
      confidence?: string | number;
      buyZone?: string;
      sellZone?: string;
      risks?: string[];
      triggers?: string[];
    } | null;
  } | null;
}

export interface ResearchBotDraftModel {
  existingId?: string;
  requestId: string;
  name: string;
  avatar: string;
  color: string;
  intervalMinutes: number;
  objective: string;
  keywordsText: string;
  watchlistText: string;
  model: string;
  approvedTools: string[];
  skills: string[];
  argumentsJson: string;
}

export interface OperationsMetricsData {
  usage: {
    tokensKnown: boolean;
    tokensTotal: string;
    tokensInput?: string;
    tokensOutput?: string;
    sessions: string;
    turns: string;
    averageDurationMs?: string;
    cost: string;
    models: Array<{ model: string; sessions: string }>;
  };
  tools: {
    clawTasks: string;
    subagentsTotal: string;
    subagentsSuccessRate: string;
    subagentsFailureRate: string;
    calls: string;
    approved: string;
    denied: string;
    items: Array<{ name: string; calls: string; failures: string; averageDuration: string }>;
  };
  reports: {
    runs: string;
    active: string;
    completed: string;
    deliveryIncomplete: string;
    excelRefreshes: string;
    datasetSnapshots: string;
    subagents: string;
    artifacts: string;
    artifactBytes: string;
    enabledSchedules: string;
  };
  datahub: {
    calls: string;
    snapshotsCount: string;
    snapshotRows: string;
    snapshotBytes: string;
    sources: Array<{ source: string; snapshots: string }>;
    recentErrors: Array<{ capability: string; failureCode: string; source?: string; at?: number }>;
  };
  services: Array<{
    id: string;
    label: string;
    port: string | number;
    processRunning: boolean;
    healthPassed: boolean;
    uptimeLabel: string;
  }>;
  lastSuccessfulCommunication?: string;
  storage: Array<{ name: string; files: string; last24hLabel: string; sizeLabel: string }>;
}

export interface OperationsWorkspacePropsContract {
  section: 'research-bots' | 'claw-views' | 'operations';
  notices?: WorkspaceNotice[];
  loading?: boolean;
  busy?: boolean;
  error?: string | null;
  message?: string | null;
  researchBots?: {
    uncertain?: boolean;
    items: ResearchBotItemModel[];
    modelOptions: WorkspaceOption[];
    toolOptions: WorkspaceOption[];
    skillOptions: WorkspaceOption[];
    draft?: ResearchBotDraftModel | null;
    history?: {
      botId: string;
      botName: string;
      loading?: boolean;
      error?: string;
      nextBefore?: string | null;
      items: Array<{
        id: string;
        statusLabel: string;
        timestampLabel: string;
        trigger: string;
        definitionVersion: number;
        sessionId?: string;
        summary?: string;
        evidenceJson?: string;
      }>;
    } | null;
  } | null;
  clawViews?: {
    view: 'projects' | 'plans' | 'skills';
    mode: 'claw' | 'fingpt';
    sessionId?: string | null;
    projectId: string;
    projects: Array<{ id: string; name: string; archived?: boolean }>;
    projectDetail?: {
      id: string;
      name: string;
      archived?: boolean;
      sessions: Array<{ id: string; title: string; href: string }>;
      files: Array<{ id: string; name: string; sessionId: string; sessionTitle: string; kindLabel: string; previewUrl?: string; url?: string; sha256?: string }>;
      datasets: Array<{ datasetId: string; name: string; sessionId: string; sessionTitle: string }>;
    } | null;
    newProjectName?: string;
    renameValue?: string;
    targetSessionId?: string;
    automations?: AutomationPlanCard[];
    runs?: Array<{
      id: string;
      name: string;
      triggerLabel: string;
      statusLabel: string;
      automationId: string;
      versionLabel: string;
      createdAtLabel: string;
      failureCode?: string;
      resultError?: string;
      resultText?: string;
      sessionId?: string;
      files?: Array<{ id: string; name: string; url?: string; previewUrl?: string }>;
    }>;
    capabilities?: Array<{ id: string; name: string; description?: string; enabled?: boolean }>;
  } | null;
  operations?: {
    range: 'today' | '7d' | '30d';
    data?: OperationsMetricsData | null;
  } | null;
  onRefresh?: () => void;
  onBotNew?: () => void;
  onBotCancel?: () => void;
  onBotDraftChange?: (patch: Partial<ResearchBotDraftModel>) => void;
  onBotSubmit?: (draft: ResearchBotDraftModel) => void;
  onBotAction?: (botId: string, action: 'edit' | 'run' | 'enable' | 'disable' | 'history' | 'delete') => void;
  onBotCloseHistory?: () => void;
  onBotOlderHistory?: () => void;
  onClawProjectSelect?: (projectId: string) => void;
  onClawProjectCreate?: (name: string) => void;
  onClawProjectRename?: (projectId: string, name: string) => void;
  onClawProjectArchive?: (projectId: string, archived: boolean) => void;
  onClawNewSession?: (projectId: string) => void;
  onClawMoveSession?: (sessionId: string, projectId: string) => void;
  onClawReferenceTargetChange?: (sessionId: string) => void;
  onClawReferenceFile?: (payload: { fileId: string; sourceSessionId: string; sha256?: string }) => void;
  onClawScheduleAction?: (action: 'refresh' | 'new-task' | 'run' | 'edit-in-chat' | 'enable' | 'disable' | 'delete', id?: string) => void;
  onClawSkillShortcut?: (skillId: string) => void;
  onOperationsRangeChange?: (range: 'today' | '7d' | '30d') => void;
}

export interface ProgressEntryItem {
  id: string;
  featureId: string;
  date: string;
  dateLabel: string;
  year: string;
  title: string;
  summary: string;
  module: string;
  statusOrKind: string;
  statusOrKindLabel: string;
  href: string;
  open?: boolean;
  blocked?: { reason: string; next: string } | null;
  scope: string;
  next: string;
  owner: string;
  included: boolean;
  platformsLabel: string;
  activationLabel: string;
  limitations: string;
  sourceUrl: string;
  evidence: Array<{ label: string; url: string }>;
}

export interface ProgressWorkspacePropsContract {
  tab: 'overview' | 'changelog';
  invalid?: boolean;
  loading?: boolean;
  error?: string | null;
  asOf?: string;
  filters: {
    status: string;
    kind: string;
    module: string;
    item?: string;
    month?: string;
  };
  modules: string[];
  entries: ProgressEntryItem[];
  months: Array<{ month: string; label: string; count: number; href: string; active?: boolean }>;
  missingTarget?: boolean;
  notices?: WorkspaceNotice[];
  onTabChange?: (tab: 'overview' | 'changelog') => void;
  onFilterChange?: (patch: Partial<ProgressWorkspacePropsContract['filters']>) => void;
  onSelectTarget?: (itemId: string) => void;
  onRetry?: () => void;
}

export interface HistorySessionItem {
  id: string;
  mode: 'fingpt' | 'claw';
  title: string;
  status: string;
  statusLabel: string;
  model?: string;
  updatedAtLabel?: string;
  deletedAtLabel?: string;
  retentionLabel?: string;
  historyWarning?: string;
  href: string;
}

export interface AccountHistoryWorkspacePropsContract {
  section: 'history' | 'account';
  notices?: WorkspaceNotice[];
  history?: {
    view: 'active' | 'deleted';
    filter: string;
    mode: 'all' | 'fingpt' | 'claw';
    sessions: HistorySessionItem[];
    busy?: boolean;
    error?: string | null;
  } | null;
  account?: {
    user?: {
      id: string;
      username: string;
      role: 'admin' | 'user' | string;
      mcp_readonly_enabled?: boolean;
      permissions?: AccountGovernancePermissions;
    } | null;
  } | null;
  onHistoryFilterChange?: (query: string) => void;
  onHistoryViewChange?: (view: 'active' | 'deleted') => void;
  onHistoryModeChange?: (mode: 'all' | 'fingpt' | 'claw') => void;
  onRenameSession?: (sessionId: string) => void;
  onDeleteSession?: (sessionId: string) => void;
  onRestoreSession?: (sessionId: string) => void;
  onPurgeSession?: (sessionId: string) => void;
  onAccountAction?: (action: string) => void;
}

export interface OverlaysHostPropsContract {
  renameDialog?: {
    open: boolean;
    sessionId?: string;
    title: string;
    error?: string;
    busy?: boolean;
  } | null;
  deleteDialog?: {
    open: boolean;
    sessionId: string;
    sessionTitle: string;
    error?: string;
    busy?: boolean;
  } | null;
  purgeDialog?: {
    open: boolean;
    sessionId: string;
    sessionTitle: string;
    error?: string;
    busy?: boolean;
  } | null;
  documentEditor?: {
    open: boolean;
    sessionId: string;
    creating?: 'docx' | 'xlsx' | 'pptx' | null;
    fileName?: string;
    format?: 'docx' | 'xlsx' | 'pptx' | string;
    revision?: string;
    busy?: boolean;
    error?: string;
    statusLine?: string;
    cleanupLine?: string;
    calculationLine?: string;
    downloadUrl?: string;
    downloadName?: string;
    targets?: Array<{ index: number; label: string; value: string; valueType: 'string' | 'number' | 'boolean' }>;
    draft?: Record<string, unknown> | null;
  } | null;
  projectEditor?: {
    open: boolean;
    id?: string | null;
    name: string;
    busy?: boolean;
    error?: string;
  } | null;
  globalInbox?: {
    open?: boolean;
    events?: Array<{
      id: string;
      kind: 'data_delay' | 'retry_failure' | 'approval' | 'research_todo' | 'notice';
      title: string;
      summary?: string;
      rootCauseKey?: string;
      status: 'pending' | 'retrying' | 'resolved' | 'succeeded' | 'dismissed';
      read?: boolean;
      timestamp: string;
      attemptNumber?: number;
      targetHref?: string;
      resourceId?: string;
      impactedItems?: string[];
      ownerLabel?: string;
      dependencyUnknown?: boolean;
    }>;
    canAccessRoute?: (href: string, resourceId?: string) => boolean;
    onClose?: () => void;
    onNavigate?: (href: string) => void;
  } | null;
  sessionMenu?: {
    open: boolean;
    sessionId: string;
    left: number;
    top: number;
    running?: boolean;
    pinned?: boolean;
    disabled?: boolean;
    hasNavigation?: boolean;
    move?: {
      left: number;
      top: number;
      width: number;
      currentProjectId: string;
      projects: Array<{ id: string; name: string; disabled?: boolean }>;
    } | null;
  } | null;
  scenarioPanel?: {
    open: boolean;
    loading?: boolean;
    busy?: boolean;
    previewing?: boolean;
    stale?: boolean;
    restoreBlocked?: boolean;
    error?: string;
    query: string;
    selectedId: string;
    items: Array<{
      id: string;
      name: string;
      description?: string;
      coverage: string[];
      steps: string[];
      examples: Array<{ question: string }>;
      expectedArtifacts: string[];
      subjectKinds?: string[];
      requiredInputs: string[];
      packId?: string;
      capabilities: Array<{ id: string; available: boolean; version?: string; executionStatus?: string; code?: string }>;
    }>;
    inputs: {
      subjectKind: 'stock' | 'industry' | 'topic' | string;
      subjectIdentity: string;
      asOf: string;
      windowStart?: string;
      question: string;
      questionPreset?: string;
      presetQuery?: string;
      cutoffAt?: string;
      materialIds: string[];
    };
    observationLocked?: boolean;
    materialMode?: 'datasets' | 'sources';
    datasets?: Array<{ datasetId: string; label: string; asOf?: string }>;
    workspaceMaterialLabel?: string;
    sourceSession?: string;
    materialSessions?: Array<{ id: string; title?: string }>;
    materialLoading?: boolean;
    sourceIds?: string[];
    sourceItems?: Array<{ key: string; label: string; selectable?: boolean; state?: string }>;
    sourceError?: string;
    previewSummary?: string;
    previewBlocked?: boolean;
    requestKey?: string;
    resultState?: string;
    resultRequirements?: string[];
    resultAsOf?: string;
    resultIdentity?: string;
  } | null;
  onRenameChange?: (title: string) => void;
  onRenameSubmit?: (title: string) => void;
  onRenameCancel?: () => void;
  onDeleteConfirm?: () => void;
  onDeleteCancel?: () => void;
  onPurgeConfirm?: () => void;
  onPurgeCancel?: () => void;
  onDocumentCreateSubmit?: (values: Record<string, string>) => void;
  onDocumentEditSubmit?: (values: Record<string, string>) => void;
  onDocumentDraftChange?: (patch: Record<string, unknown>) => void;
  onDocumentTargetChange?: (targetIndex: number) => void;
  onDocumentClose?: () => void;
  onProjectEditorChange?: (name: string) => void;
  onProjectEditorSubmit?: (name: string) => void;
  onProjectEditorClose?: () => void;
  onSessionMenuAction?: (action: string, payload?: Record<string, string>) => void;
  onSessionMenuHoverMove?: (open: boolean) => void;
  onSessionMenuClose?: () => void;
  onScenarioFieldChange?: (field: string, value: string | string[]) => void;
  onScenarioPreview?: () => void;
  onScenarioFreeze?: () => void;
  onScenarioLookup?: () => void;
  onScenarioOpen?: () => void;
  onScenarioIndependent?: () => void;
  onScenarioClose?: () => void;
}
