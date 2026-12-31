import type { WorkspaceNotice } from './common';

export interface ReportProjectSummary {
  id: string;
  name: string;
  description?: string;
  status: string;
  statusLabel: string;
  currentVersion?: number | null;
  executionMode?: string;
  instituteGroup?: string;
  skillIds?: string[];
  datahubTools?: string[];
  deliveryFormats: string[];
  blockCount?: number;
  blockTitles?: string[];
  stepCount?: number;
  channels?: string[];
  chartCount?: number;
  tableCount?: number;
  narrativeCount?: number;
  resourceCount?: number;
  historicalCount?: number;
  runCount?: number;
  recentRuns?: Array<{
    id: string;
    status: string;
    statusLabel: string;
    periodLabel?: string;
    finalizationStatus?: string;
  }>;
  scheduleKind?: string;
  scheduleEnabled?: boolean;
  dispatchMode?: string;
  nextRunAtLabel?: string;
  isDue?: boolean;
  dueReason?: string;
  pendingRunCount?: number;
  latestRun?: {
    id: string;
    status?: string;
    statusLabel: string;
    periodLabel?: string;
    agentName?: string;
    updatedAtLabel: string;
    finalizationStatus?: string;
    finalizationLabel: string;
  } | null;
}

export interface ReportWorkflowStepModel {
  id: string;
  order: number;
  title: string;
  stage: string;
  channels: string[];
  tool?: string;
  workbook?: string;
  instruction: string;
  targets: string[];
}

export interface ReportRunStepStateModel extends ReportWorkflowStepModel {
  status: 'pending' | 'running' | 'completed' | 'skipped' | 'failed';
  note?: string;
  updatedAtLabel?: string;
}

export interface ReportContentBlueprintModel {
  charts: Array<{
    id: string;
    title: string;
    workbook: string;
    sheet: string;
    chartType: string;
    nativePart: string;
    series: string[];
  }>;
  tables: Array<{
    id: string;
    title: string;
    workbook: string;
    sheet: string;
    columns: string[];
    filterSummary: string;
  }>;
  narratives: Array<{
    id: string;
    title: string;
    mode: string;
    targetWords?: number;
    maxWords?: number;
    minNewsCount?: number;
    keywords: string[];
    workbook: string;
    sourceRefs: string[];
  }>;
  fields: Array<{ id: string; title: string; sourceKind: string }>;
  retrieval?: {
    mode: string;
    topK?: number;
    rerankEnabled: boolean;
    rerankProvider: string;
  };
  complianceConstraints: string[];
  forbiddenTerms: string[];
  templateAssets: string[];
}

export interface ReportRunDetailModel {
  id: string;
  version: number;
  trigger: string;
  executionMode?: 'external_harness' | 'local_claw' | string;
  status: string;
  statusLabel: string;
  executionPurpose: 'production' | 'historical_acceptance' | string;
  periodLabel: string;
  agentName?: string;
  summary?: string;
  revisionOf?: string;
  revisionNotes?: string;
  reviewNotes?: string;
  reviewedAtLabel?: string;
  evidence?: Array<{ source: string; tool: string; asOf: string; note: string }>;
  stepStates?: ReportRunStepStateModel[];
  webhookDelivery?: { status: string; statusCode?: number; error?: string };
  dataStatus?: string;
  qualityStatus?: string;
  deliveryStatus?: string;
  finalizationStatus?: string;
  dataStatusLabel: string;
  qualityStatusLabel: string;
  deliveryStatusLabel: string;
  finalizationStatusLabel: string;
  weeklyDataSourceLabel?: string;
  weeklyCutoff?: string;
  frozenAt?: string;
  updatedAtLabel?: string;
  createdAtLabel?: string;
  sessionId?: string;
  failureCode?: string;
  missing?: string[];
  monitoringEnded?: boolean;
  canCancel?: boolean;
  canRetry?: boolean;
  retryLabel?: string;
  invalid?: boolean;
  artifacts: Array<{
    name: string;
    format?: string;
    size?: number;
    sizeLabel?: string;
    source?: string;
    url?: string;
    previewUrl?: string;
    valid: boolean;
  }>;
  evidenceSummary?: {
    datasetSnapshotSha256?: string;
    refreshManifestCount?: number;
    subagents?: Array<{ name: string; status: string }>;
  };
}

export interface ReportProjectDetailModel {
  id: string;
  name: string;
  description?: string;
  status: string;
  statusLabel: string;
  currentVersion?: number | null;
  executionMode?: string;
  instituteGroup?: string;
  skillIds?: string[];
  datahubTools?: string[];
  instructions?: string;
  isDue?: boolean;
  dueReason?: string;
  deliveryFormats: string[];
  ready: boolean;
  isWeeklyExcel: boolean;
  runs: ReportRunDetailModel[];
  resources: Array<{
    roleLabel: string;
    path: string;
    excluded?: boolean;
    downloadUrl?: string;
    sizeLabel: string;
  }>;
  providers: Array<{ id: string; name: string; ready: boolean; health: string }>;
  workbookPolicies: Array<{
    workbook: string;
    name?: string;
    providersText: string;
    requiredCellCount?: number;
    sheetGroups?: string[];
    requiredDateCell?: string;
    maxAgeDays?: number;
    stabilityChecks?: number;
    timeoutSeconds?: number;
  }>;
  workflowSteps?: ReportWorkflowStepModel[];
  contentBlueprint?: ReportContentBlueprintModel;
  blocks: Array<{ id?: string; kind: string; title: string; required: boolean; sourceRefs?: string[] }>;
  versions: Array<{ version: number; current: boolean; published: boolean }>;
  historicalArtifacts: Array<{ name: string; sizeLabel: string }>;
  schedule: {
    kind: 'manual' | 'once' | 'daily' | 'weekly' | 'monthly';
    onceAt: string;
    weekday: number;
    dayOfMonth?: number;
    hour: number;
    minute: number;
    timezone: string;
    enabled: boolean;
    dispatchMode?: 'mcp_pull' | 'webhook' | 'local_claw';
    webhookUrl?: string;
    nextRunAtLabel?: string;
    lastTriggeredAtLabel?: string;
    canEnable: boolean;
  };
  weeklyProductionSummary?: string;
}

export interface ReportsWorkspacePropsContract {
  reportView?: 'desk' | 'workflows' | 'library' | 'local' | 'team' | 'templates';
  reportEditor?: boolean;
  allowed: boolean;
  invalid?: boolean;
  loading?: boolean;
  busy?: boolean;
  error?: string | null;
  notices?: WorkspaceNotice[];
  projectId?: string;
  activeTab: 'production' | 'configuration' | 'history';
  selectedRunId?: string;
  directoryFilters: { query: string; status: string };
  allItems?: ReportProjectSummary[];
  items: ReportProjectSummary[];
  detail?: ReportProjectDetailModel | null;
  onRefresh?: () => void;
  onSelectProject?: (projectId: string) => void;
  onDirectoryFilterChange?: (filters: { query: string; status: string }) => void;
  onTabChange?: (tab: 'production' | 'configuration' | 'history') => void;
  onSelectRun?: (runId: string) => void;
  onTriggerRun?: (projectId: string, historical: boolean) => void;
  onCancelRun?: (runId: string) => void;
  onRetryRun?: (runId: string) => void;
  onProbeProvider?: (providerId: string) => void;
  onSaveSchedule?: (projectId: string, values: {
    kind: 'manual' | 'once' | 'daily' | 'weekly' | 'monthly';
    onceAt?: string;
    weekday?: number;
    dayOfMonth?: number;
    hour?: number;
    minute?: number;
    timezone?: string;
    enabled?: boolean;
    dispatchMode?: 'mcp_pull' | 'webhook' | 'local_claw';
    webhookUrl?: string;
  }) => void;
  onQuickCreate?: (payload: {
    workflow_id: string;
    name: string;
    description?: string;
    institute_group?: string;
    skill_ids?: string[];
    datahub_tools?: string[];
    instructions?: string;
    blocks?: Array<{ id: string; title: string; kind: string; required: boolean; source_refs: string[] }>;
    steps?: Array<{
      id: string;
      title: string;
      stage?: string;
      channels?: string[];
      instruction?: string;
    }>;
    delivery_formats?: string[];
    schedule?: Record<string, unknown> | null;
    publish?: boolean;
  }) => Promise<unknown> | void;
  onRenameWorkflow?: (projectId: string, name: string) => Promise<unknown> | void;
  onReorderWorkflows?: (workflowIds: string[]) => Promise<unknown> | void;
  onDeleteWorkflow?: (projectId: string, name?: string) => Promise<unknown> | void;
  onDispatchHarness?: (
    projectId: string,
    payload: {
      periodLabel?: string;
      agentName?: string;
      revisionNotes?: string;
      webhookUrl?: string;
      openHarnessBridge?: boolean;
    },
  ) => Promise<unknown> | void;
  onUploadArtifact?: (
    runId: string,
    files: FileList | File[],
    opts?: { markReadyForReview?: boolean },
  ) => Promise<unknown> | void;
  onReviewRun?: (
    runId: string,
    payload: { decision: 'approve' | 'reject'; notes?: string; redispatch?: boolean },
  ) => Promise<unknown> | void;
  onSaveSpec?: (
    projectId: string,
    manifestPatch: Record<string, unknown>,
    opts?: { publish?: boolean; workflow?: { steps: Array<Record<string, unknown>> } },
  ) => Promise<unknown> | void;
  onUploadTemplate?: (projectId: string, file: File, targetDir?: string) => Promise<unknown> | void;
  onFetchBrief?: (projectId: string, runId?: string) => Promise<{
    clipboard_prompt?: string;
    codex_cron_prompt?: string;
    [key: string]: unknown;
  } | null>;
}

export interface LocalReportEntry {
  name: string;
  rel_path: string;
  kind: 'dir' | 'file';
  ext?: string;
  size?: number;
  mtime?: number | null;
}

export interface LocalReportsListResponse {
  mounted: boolean;
  root_name?: string | null;
  subpath?: string;
  entries: LocalReportEntry[];
}

export interface LocalReportFileResponse {
  kind: 'markdown' | 'pdf';
  name: string;
  rel_path: string;
  ext?: string;
  size?: number;
  content?: string;
  mime?: string;
  content_base64?: string;
}

export interface TeamReportItem {
  id: string;
  title: string;
  summary?: string;
  symbols?: string[];
  kind: 'markdown' | 'pdf';
  ext?: string;
  filename?: string;
  size?: number;
  author_id?: string;
  author_username?: string;
  target_groups?: string[];
  published_at?: number | null;
}

export interface TeamReportDetailResponse extends TeamReportItem {
  content?: string;
}
