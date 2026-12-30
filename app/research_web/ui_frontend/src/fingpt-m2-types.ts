export type ResearchPanelTabId = 'sources' | 'activity' | 'files' | 'notes';

export interface ResearchSource {
  id: string;
  title: string;
  url?: string;
  provider?: string;
  institution?: string;
  sourceDate?: string;
  queryGroup?: string;
  asof?: string;
  accessedAt?: string;
  sourceKind?: 'datahub' | 'web' | 'document';
  turnId?: string;
  excerpt?: string;
  channel?: string;
  datasetId?: string;
  row_offset?: number;
  cached?: boolean;
  localLakeHit?: boolean;
  count?: number;
  visitCount?: number;
  collabBranchId?: string;
  agentLabel?: string;
  harnessId?: string;
  modelId?: string;
}

export type CrossReviewPerspective = 'data_audit' | 'red_team' | 'comprehensive';

export interface CrossReviewMeta {
  targetTurnId?: string;
  targetHarnessId?: string;
  targetHarnessName?: string;
  targetModel?: string;
  reviewerHarnessId: string;
  reviewerHarnessName?: string;
  reviewerModel?: string;
  perspective: CrossReviewPerspective | string;
  perspectiveLabel?: string;
  instructions?: string;
}

export interface CollaborationWorkerSelection {
  harnessId: string;
  harnessName?: string;
  model?: string;
  reasoningEffort?: string;
  role?: string;
}

export interface CollaborationConfig {
  enabled: boolean;
  workers: CollaborationWorkerSelection[];
}

export interface CollaborationBranchState {
  subagentId?: string;
  collabBranchId: string;
  agentLabel?: string;
  role?: string;
  taskTitle?: string;
  taskPrompt?: string;
  readOnly?: boolean;
  stepCount?: number;
  harnessId: string;
  harnessName?: string;
  modelId?: string;
  status: 'pending' | 'running' | 'completed' | 'failed' | 'cancelled' | string;
  currentAction?: string;
  elapsedMs?: number | null;
  usage?: ResearchTurnTokenUsage | null;
  error?: string;
  artifactDir?: string;
  summaryFile?: string;
  artifactPaths?: string[];
  summaryExcerpt?: string;
  summaryTruncated?: boolean;
  rerunCount?: number;
}

export interface CollaborationMeta {
  enabled: boolean;
  dispatchMode?: 'outline_parallel' | 'dynamic_subagents' | 'multi_harness' | string;
  maxConcurrency?: number;
  outlineChapters?: string[];
  synthesisChapters?: string[];
  stage?: 'plan' | 'workers' | 'synthesis' | 'completed' | 'failed' | 'cancelled' | string;
  lead?: {
    harnessId?: string;
    harnessName?: string;
    modelId?: string;
    status?: string;
    elapsedMs?: number | null;
    usage?: ResearchTurnTokenUsage | null;
  };
  branches: CollaborationBranchState[];
  synthesisStatus?: string;
  failedBranches?: string[];
}

export type ConfirmedOutlineDeliverable = 'xlsx' | 'chart' | 'memo';

export interface ConfirmedOutlineChapterSpec {
  title: string;
  deliverables?: ConfirmedOutlineDeliverable[];
  skillId?: string;
  skillName?: string;
  subtasks?: string[];
}

export interface ConfirmedOutlineInput {
  chapters: string[];
  supplementNote?: string;
  sourceTurnId?: string;
  chapterSpecs?: ConfirmedOutlineChapterSpec[];
}

export type CompareWindowId = '1m' | '3m' | '6m' | 'ytd' | '1y' | '3y' | '5y' | 'custom';
export type CompareDimensionId = 'performance' | 'profitability' | 'valuation' | 'risk';
export type CompareProfileId = 'stock' | 'etf' | 'commodity' | 'mixed';
export type CompareAssetClass = 'stock' | 'etf' | 'fund' | 'index' | 'commodity' | 'fx';

export interface CompareOptionsPayload {
  window?: CompareWindowId;
  dimensions?: CompareDimensionId[];
  start_date?: string;
  end_date?: string;
  startDate?: string;
  endDate?: string;
  benchmark_symbol?: string | null;
  benchmarkSymbol?: string | null;
  base_symbol?: string | null;
  baseSymbol?: string | null;
}

export interface ComparePreviewPayload {
  tickers: ReferencedTickerPayload[];
  window: CompareWindowId;
  dimensions?: CompareDimensionId[];
  startDate?: string;
  endDate?: string;
  start_date?: string;
  end_date?: string;
  asOf?: string;
  benchmarkSymbol?: string | null;
  benchmark_symbol?: string | null;
  baseSymbol?: string | null;
  base_symbol?: string | null;
}

export interface CompareBundleAsset {
  symbol: string;
  name: string;
  market?: string;
  asset_type?: string;
  asset_class?: CompareAssetClass | string;
  currency?: string;
  unit?: string | null;
  latest_price?: number | null;
  change_pct?: number | null;
  period_return_pct?: number | null;
  annualized_return_pct?: number | null;
  annualized_vol_pct?: number | null;
  max_drawdown_pct?: number | null;
  return_drawdown_ratio?: number | null;
  sharpe_ratio?: number | null;
  calmar_ratio?: number | null;
  win_rate_pct?: number | null;
  corr_vs_base?: number | null;
  excess_return_pct?: number | null;
  beta?: number | null;
  information_ratio?: number | null;
  avg_daily_amount_yi?: number | null;
  period_turnover_pct?: number | null;
  net_inflow_yi?: number | null;
  margin_balance_yi?: number | null;
  market_cap_yi?: number | null;
  pe_ttm?: number | null;
  pb?: number | null;
  ps_ttm?: number | null;
  dividend_yield_pct?: number | null;
  forward_pe?: number | null;
  consensus_growth_pct?: number | null;
  peg?: number | null;
  pe_percentile_3y?: number | null;
  pb_percentile_3y?: number | null;
  report_date?: string | null;
  revenue_yi?: number | null;
  net_profit_yi?: number | null;
  revenue_yoy_pct?: number | null;
  net_profit_yoy_pct?: number | null;
  gross_margin_pct?: number | null;
  net_margin_pct?: number | null;
  roe_pct?: number | null;
  ocf_yi?: number | null;
  ocf_to_net_profit?: number | null;
  debt_to_asset_pct?: number | null;
  fund_aum_yi?: number | null;
  management_fee_pct?: number | null;
  custody_fee_pct?: number | null;
  total_fee_pct?: number | null;
  tracking_target?: string | null;
  fund_benchmark?: string | null;
  fund_manager?: string | null;
}

export interface CompareBundleMetricRow {
  key: string;
  dimension: CompareDimensionId | string;
  group?: 'market_liquidity' | 'risk' | 'valuation' | 'quality' | 'fund_profile' | string;
  group_label?: string;
  label: string;
  format: 'signed_pct' | 'pct' | 'ratio' | 'number_yi' | 'signed_yi' | 'corr' | 'text' | string;
  unit?: string;
  better?: 'high' | 'low' | null;
  values: Record<string, number | string | null | undefined>;
  best_symbols?: string[];
}

export interface CompareAnnualReturnRow {
  year: number;
  values: Record<string, number | null | undefined>;
  best_symbols?: string[];
  trading_days?: number;
  is_partial?: boolean;
  label_suffix?: string | null;
}

export interface CompareCorrelationMatrix {
  symbols: string[];
  matrix: Array<Array<number | null>>;
}

export interface CompareBenchmarkOverlay {
  symbol: string;
  name: string;
  normalized_series: Array<number | null>;
  total_return_pct?: number | null;
  max_drawdown_pct?: number | null;
  start_date?: string | null;
  end_date?: string | null;
  trading_days?: number;
}

export interface CompareBundle {
  version?: number;
  compare_profile?: CompareProfileId | string;
  window?: CompareWindowId | string;
  window_label?: string;
  start_date?: string | null;
  end_date?: string | null;
  dimensions?: string[];
  as_of?: string;
  base_symbol?: string | null;
  benchmark_symbol?: string | null;
  risk_free_rate_pct?: number | null;
  pairwise_correlation?: number | null;
  date_range?: {
    start?: string;
    end?: string;
    trading_days?: number;
    alignment_mode?: string;
  };
  assets: CompareBundleAsset[];
  metrics: CompareBundleMetricRow[];
  annual_returns?: CompareAnnualReturnRow[];
  correlation_matrix?: CompareCorrelationMatrix | null;
  benchmark?: CompareBenchmarkOverlay | null;
  chart_path?: string | null;
  bundle_path?: string | null;
  chart_spec?: InteractiveChartSpec | null;
  providers?: string[];
  gaps?: string[];
}

export interface FocusSelection {
  text: string;
  note?: string | null;
  heading?: string | null;
  turnId?: string | null;
}

export interface ChartDataPointObject {
  x: number | string;
  y: number | null;
  label?: string;
}

export type ChartDataPoint = number | null | ChartDataPointObject | [number | string, number | null];

export interface ChartReferenceLineSpec {
  value: number;
  label?: string;
  axis?: 'left' | 'right';
  style?: 'dashed' | 'solid';
}

export interface ChartSeriesSpec {
  name: string;
  data: ChartDataPoint[];
  axis?: 'left' | 'right';
  unit?: string;
  type?: 'line' | 'bar' | 'area' | 'scatter';
  badge?: string;
  data_labels?: boolean | Array<string | number | null>;
  is_benchmark?: boolean;
  style?: 'dashed' | 'solid';
}

export interface ChartViewSpec {
  id: string;
  label: string;
  type?: 'line' | 'bar' | 'dual_axis' | 'area' | 'scatter';
  subtitle?: string;
  footnote?: string;
  source_note?: string;
  show_data_labels?: boolean;
  x_axis?: {
    label?: string;
    categories?: Array<string | number>;
  };
  y_axis?: {
    label?: string;
    unit?: string;
  };
  y_axis_right?: {
    label?: string;
    unit?: string;
  };
  series: ChartSeriesSpec[];
  reference_lines?: ChartReferenceLineSpec[];
}

export interface InteractiveChartSpec {
  version?: number;
  type: 'line' | 'bar' | 'dual_axis' | 'area' | 'scatter';
  title: string;
  subtitle?: string;
  x_axis?: {
    label?: string;
    categories?: Array<string | number>;
  };
  y_axis?: {
    label?: string;
    unit?: string;
  };
  y_axis_right?: {
    label?: string;
    unit?: string;
  };
  series: ChartSeriesSpec[];
  reference_lines?: ChartReferenceLineSpec[];
  show_data_labels?: boolean;
  views?: ChartViewSpec[];
  default_view?: string;
  footnote?: string;
  source_note?: string;
}

export interface TodoProgressItem {
  id: string;
  text: string;
  checked: boolean;
  level: number;
  group: string;
}

export interface TodoTreeChild {
  id: string;
  number: string;
  title: string;
  done: boolean;
  notePath?: string;
}

export interface TodoTreeTopic {
  id: string;
  number: string;
  title: string;
  done: boolean;
  completedCount: number;
  totalCount: number;
  children: TodoTreeChild[];
}

export interface TodoProgress {
  path: string;
  total: number;
  completed: number;
  items: TodoProgressItem[];
  tree?: TodoTreeTopic[];
}

export interface AiNoteGroupFile {
  path: string;
  name: string;
  title: string;
  previewUrl?: string;
  sizeBytes?: number | null;
}

export interface AiNoteGroup {
  id: string;
  number?: string;
  title: string;
  done?: boolean;
  completedCount?: number;
  totalCount?: number;
  todoItems: TodoProgressItem[];
  notes: AiNoteGroupFile[];
}

export type InlineTokenKind =
  | 'text'
  | 'skill'
  | 'ticker'
  | 'file'
  | 'knowledge'
  | 'report'
  | 'asof'
  | 'plan'
  | 'quote';

export interface InlineTokenPayload {
  kind: InlineTokenKind;
  text?: string;
  id?: string;
  label?: string;
  note?: string;
  heading?: string;
  turn_id?: string;
  prefix?: string;
  suffix?: string;
  symbol?: string;
  market?: string;
  asset_type?: string;
  path?: string;
  ext?: string;
  source_type?: string;
  date?: string;
  version?: string;
}

export interface ReferencedTickerPayload {
  symbol: string;
  name?: string;
  market?: string;
  asset_type?: string;
}

export interface ReferencedMaterialPayload {
  source_type: 'session_file' | 'knowledge' | 'report';
  id: string;
  title?: string;
  path?: string;
  version?: string;
}

export interface MentionTickerItem {
  kind: 'ticker';
  id: string;
  symbol: string;
  code: string;
  name: string;
  market?: string;
  assetType?: string;
  subtitle?: string;
}

export interface MentionSessionFileItem {
  kind: 'session_file';
  id: string;
  path: string;
  name: string;
  title: string;
  category?: string;
  sizeBytes?: number | null;
  subtitle?: string;
}

export interface MentionKnowledgeItem {
  kind: 'knowledge';
  id: string;
  sourceId: string;
  title: string;
  version?: string;
  kbName?: string;
  format?: string;
  subtitle?: string;
}

export interface MentionReportItem {
  kind: 'report';
  id: string;
  sourceId: string;
  title: string;
  version?: string;
  periodLabel?: string;
  format?: string;
  subtitle?: string;
}

export interface MentionsResponse {
  query: string;
  tickers: MentionTickerItem[];
  sessionFiles: MentionSessionFileItem[];
  knowledge: MentionKnowledgeItem[];
  reports: MentionReportItem[];
}

export interface ResearchStep {
  title: string;
  detail?: string;
  args?: string;
  status: string;
  kind?: string;
  name?: string;
  innerToolName?: string;
  skillId?: string;
  skillName?: string;
  sourceIds?: string[];
  callId?: string;
  at?: number;
  ms?: number;
  subId?: string;
  seq?: number;
  reason?: string;
  hint?: string;
  group?: string;
  pct?: number;
  turnId?: string;
  collabBranchId?: string;
  agentLabel?: string;
  harnessId?: string;
  modelId?: string;
}

export interface ResearchTimelineItem {
  id: string;
  seq: number;
  turnId?: string;
  type: 'narration' | 'action' | 'system_milestone' | 'final_answer' | string;
  kind:
    | 'narration'
    | 'tool_call'
    | 'command'
    | 'file_write'
    | 'file_read'
    | 'web_search'
    | 'skill'
    | 'thinking'
    | 'compaction'
    | 'handoff'
    | 'steer'
    | 'collab_plan'
    | 'collab_synthesis'
    | 'final_answer'
    | string;
  toolName?: string;
  innerToolName?: string;
  skillId?: string;
  skillName?: string;
  status: 'running' | 'completed' | 'failed' | 'info' | string;
  summary: string;
  detail?: string;
  args?: string;
  durationMs?: number;
  createdAt?: string;
  collabBranchId?: string;
  agentLabel?: string;
  harnessId?: string;
  modelId?: string;
}

export interface MountedMcpModule {
  id: string;
  label: string;
  enabled: boolean;
}

export interface MountedSkillItem {
  id: string;
  name: string;
  pinned?: boolean;
  source?: 'explicit' | 'auto' | string;
}

export interface MountedCapabilities {
  mcpModules: MountedMcpModule[];
  activeSkills: MountedSkillItem[];
  pinnedSkills: MountedSkillItem[];
  asOf?: string;
}

export interface FinGPTSkillItem {
  id: string;
  name: string;
  description?: string;
  category?: string;
  instituteGroup?: string;
  instituteGroupName?: string;
  assetCount?: number;
}

export interface ResearchTurnTokenUsage {
  inputTokens?: number | null;
  outputTokens?: number | null;
  cacheReadTokens?: number | null;
  totalTokens?: number | null;
}

export interface ResearchTurnMeta {
  turnId?: string;
  turnKind?: 'standard' | 'cross_review' | 'collaboration' | string;
  harnessId?: string;
  harnessName?: string;
  model?: string;
  reasoningEffort?: string;
  transportUsed?: string;
  mode?: string;
  deepResearch?: boolean;
  planFirst?: boolean;
  compareMode?: boolean;
  confirmedOutline?: ConfirmedOutlineInput;
  status?: string;
  resumedNative?: boolean;
  handoffApplied?: boolean;
  durationMs?: number | null;
  startedAt?: string;
  completedAt?: string;
  tokenUsage?: ResearchTurnTokenUsage | null;
  crossReviewMeta?: CrossReviewMeta;
  collaborationMeta?: CollaborationMeta;
}

export interface ResearchTurnActivity {
  id: number | string;
  turnId?: string;
  roundNumber: number;
  question?: string;
  mode?: string;
  status?: string;
  plan: ResearchStep[];
  steps: ResearchStep[];
  timeline?: ResearchTimelineItem[];
  turnMeta?: ResearchTurnMeta;
}

export interface WorkspaceFileLineage {
  scriptPath?: string;
  dataPaths?: string[];
}

export interface WorkspaceFileItem {
  path: string;
  name: string;
  category: string;
  sizeBytes?: number | null;
  mimeType?: string;
  modifiedAt?: string;
  previewUrl?: string;
  downloadUrl?: string;
  includedInTurn?: boolean;
  sourceType?: string;
  sourceId?: string;
  version?: string;
  sha256?: string;
  title?: string;
  lineage?: WorkspaceFileLineage;
  collabBranchId?: string;
  agentLabel?: string;
  harnessId?: string;
  modelId?: string;
}

export interface UserNotesState {
  content: string;
  injectToContext: boolean;
  updatedAt: number;
}

export interface AiNoteItem {
  id: string;
  turnId?: string;
  title: string;
  content: string;
  createdAt?: number;
  harnessName?: string;
}

export interface SessionOrganization {
  pinned: boolean;
  archived: boolean;
  folderId: string | null;
}

export interface QualitySummary {
  sourceCount: number;
  datahubCount: number;
  webCount: number;
  documentCount: number;
  gaps: string[];
}

export interface LibraryKnowledgeItem {
  sourceType: 'knowledge';
  sourceId: string;
  title: string;
  version?: string;
  updatedAt?: string;
  kbName?: string;
  excerpt?: string;
  format?: string;
  available: boolean;
}

export interface LibraryReportItem {
  sourceType: 'report';
  sourceId: string;
  title: string;
  version?: string;
  periodLabel?: string;
  workflowId?: string;
  format?: string;
  updatedAt?: string;
  excerpt?: string;
  available: boolean;
}

export interface SpreadsheetGridCell {
  v: string;
  bold?: boolean;
  italic?: boolean;
  fg?: string;
  bg?: string;
  align?: 'left' | 'center' | 'right';
  numFmt?: string;
  isNum?: boolean;
}

export interface SpreadsheetMergedCell {
  r: number;
  c: number;
  rowSpan: number;
  colSpan: number;
}

export interface SpreadsheetGrid {
  rowCount: number;
  colCount: number;
  totalRows: number;
  totalCols: number;
  truncatedRows: boolean;
  truncatedCols: boolean;
  columnWidths: number[];
  rowHeights: Array<number | null>;
  mergedCells: SpreadsheetMergedCell[];
  rows: SpreadsheetGridCell[][];
}

export interface FilePreviewResponse {
  path: string;
  name: string;
  kind: 'image' | 'table' | 'text' | 'pdf' | 'chart' | 'binary' | string;
  mimeType: string;
  sizeBytes?: number | null;
  previewUrl: string;
  downloadUrl: string;
  text?: string;
  truncated?: boolean;
  columns?: string[];
  rows?: unknown[][];
  totalRows?: number;
  totalCols?: number;
  truncatedCols?: boolean;
  tableFormat?: 'xlsx' | 'csv' | 'tsv' | string;
  sheetNames?: string[];
  sheetCount?: number;
  activeSheet?: string;
  headers?: string[];
  rawText?: string;
  rawTruncated?: boolean;
  grid?: SpreadsheetGrid | null;
  chartSpec?: InteractiveChartSpec | null;
}

export interface SessionFolderItem {
  id: string;
  name: string;
  createdAt?: number;
  updatedAt?: number;
  sessionCount?: number;
}

export interface ResearchStudyItem {
  id: string;
  title: string;
  href: string;
  running: boolean;
  mode: string;
  time: number;
  model?: string;
  harnessId?: string;
  harnessName?: string;
  sessionFamily?: 'external_harness' | 'builtin' | string;
  status: string;
  progress?: number;
  turnCount?: number;
  deepResearch?: boolean;
  pinned?: boolean;
  archived?: boolean;
  folderId?: string | null;
  snippet?: string;
  matchFields?: string[];
}

export interface FinGPTM2Api {
  uploadFiles: (files: File[]) => Promise<{ uploaded: WorkspaceFileItem[]; inputFiles: WorkspaceFileItem[] }>;
  toggleInputInclusion: (relPath: string, includedInTurn: boolean) => Promise<{ item: WorkspaceFileItem | null; inputFiles: WorkspaceFileItem[] }>;
  deleteInputFile: (relPath: string) => Promise<{ removed: string; inputFiles: WorkspaceFileItem[] }>;
  searchKnowledge: (query?: string, limit?: number) => Promise<LibraryKnowledgeItem[]>;
  searchReports: (query?: string, limit?: number) => Promise<LibraryReportItem[]>;
  addReference: (payload: { sourceType: 'knowledge' | 'report'; sourceId: string; version?: string; title?: string }) => Promise<{ item: WorkspaceFileItem | null; inputFiles: WorkspaceFileItem[] }>;
  previewFile: (relPath: string, opts?: { sheet?: string; maxRows?: number; maxCols?: number; signal?: AbortSignal }) => Promise<FilePreviewResponse>;
  listFiles?: () => Promise<WorkspaceFileItem[]>;
  getNotes: () => Promise<{ userNotes: UserNotesState; aiNotes: AiNoteItem[] }>;
  saveNotes: (payload: { content?: string; injectToContext?: boolean }) => Promise<{ userNotes: UserNotesState; aiNotes: AiNoteItem[] }>;
  excerptToNotes: (payload: { text: string; sourceLabel?: string; sourceId?: string }) => Promise<{ userNotes: UserNotesState; aiNotes: AiNoteItem[] }>;
  notesExportUrl: (format?: 'md' | 'docx') => string;
  listFolders: () => Promise<SessionFolderItem[]>;
  createFolder: (name: string) => Promise<{ item: SessionFolderItem | null; items: SessionFolderItem[] }>;
  renameFolder: (folderId: string, name: string) => Promise<{ item: SessionFolderItem | null; items: SessionFolderItem[] }>;
  deleteFolder: (folderId: string) => Promise<{ deleted: string; unboundSessionIds: string[]; items: SessionFolderItem[] }>;
  updateOrganization: (sessionId: string, payload: { title?: string; pinned?: boolean; archived?: boolean; folderId?: string | null }) => Promise<{ sessionId: string; title: string; organization: SessionOrganization }>;
  searchSessions: (opts?: { q?: string; status?: string; mode?: string; folderId?: string; limit?: number }) => Promise<{ total: number; items: ResearchStudyItem[] }>;
  listSkills?: (query?: string) => Promise<FinGPTSkillItem[]>;
  searchMentions?: (query?: string, opts?: { sessionId?: string; limit?: number; signal?: AbortSignal }) => Promise<MentionsResponse>;
  previewCompare?: (
    payload: ComparePreviewPayload,
    opts?: { signal?: AbortSignal },
  ) => Promise<CompareBundle>;
  updateContext?: (payload: {
    pinnedSkills?: string[];
    asOf?: string;
    clearAsOf?: boolean;
    notifyOnComplete?: boolean;
    notifyChannelIds?: string[];
  }) => Promise<Record<string, unknown>>;
}

export interface ServerExportResult {
  blob: Blob;
  filename: string;
  contentType: string;
  format: string;
  chartsCount: number;
  sourcesCount: number;
}

export interface DeliveryChannelTarget {
  id: string;
  name: string;
  kind: string;
  enabled: boolean;
  configured?: boolean;
}

export interface ReportProjectTarget {
  id: string;
  title: string;
  status: string;
}

export interface LinkageTargetsResponse {
  knowledge: {
    enabled: boolean;
    configured: boolean;
    kbId: string;
    settingsRoute: string;
  };
  deliveryChannels: DeliveryChannelTarget[];
  reportProjects: ReportProjectTarget[];
  automationRoute: string;
}

export interface SendDeliveryResult {
  ok: boolean;
  results: Array<{
    channelId: string;
    channelName: string;
    kind: string;
    status: string;
    errorCode: string;
  }>;
  sentAt: string;
}

export interface AutomationPrefillPayload {
  read_only: boolean;
  created: boolean;
  source_session_id: string;
  title: string;
  prompt: string;
  symbols?: string[];
  schedule_hint?: {
    schedule_kind?: 'daily' | 'weekly' | 'monthly' | 'once' | string;
    timezone?: string;
    time?: string;
    weekday?: number;
  };
  storage_key?: string;
  target_route?: string;
}

export interface FinGPTM3Api {
  exportSession: (payload: {
    format: 'docx' | 'pdf' | 'zip' | 'md';
    scope?: 'report' | 'notes';
    turnId?: string;
    title?: string;
    markdown?: string;
    includeCharts?: boolean;
    includeDatahubCsv?: boolean;
    zipFormats?: Array<'md' | 'docx' | 'pdf'>;
  }) => Promise<ServerExportResult>;
  listLinkageTargets: () => Promise<LinkageTargetsResponse>;
  saveToKnowledge: (payload?: {
    scope?: 'report' | 'notes';
    turnId?: string;
    kbId?: string;
    title?: string;
    markdown?: string;
  }) => Promise<Record<string, unknown>>;
  sendToDelivery: (payload: {
    channelIds: string[];
    turnId?: string;
    title?: string;
    summary?: string;
    attachmentFormat?: 'none' | 'md' | 'docx' | 'pdf' | 'zip';
  }) => Promise<SendDeliveryResult>;
  handoffToReportProject: (payload?: {
    workflowId?: string;
    turnId?: string;
    title?: string;
    markdown?: string;
    attachWorkspaceCharts?: boolean;
  }) => Promise<Record<string, unknown>>;
  getAutomationPrefill: (payload?: {
    turnId?: string;
    title?: string;
    prompt?: string;
    scheduleKind?: 'daily' | 'weekly' | 'monthly' | 'once';
  }) => Promise<AutomationPrefillPayload>;
  steerTurn?: (payload: {
    instruction: string;
    mode?: string;
    harnessId?: string;
    model?: string;
    reasoningEffort?: string;
    asOf?: string;
    selectedSkills?: string[];
    focusSelection?: FocusSelection;
    selectedInputFiles?: string[];
    onEvent?: (eventType: string, payload: Record<string, unknown>, seq: number) => void;
    onDone?: (finalEvent?: { eventType: string; payload: Record<string, unknown>; lastSeq: number }) => void;
    signal?: AbortSignal;
  }) => Promise<{ lastSeq: number; status: string }>;
  resumeTurn?: (payload?: {
    harnessId?: string;
    model?: string;
    reasoningEffort?: string;
    mode?: string;
    instruction?: string;
    selectedSkills?: string[];
    onEvent?: (eventType: string, payload: Record<string, unknown>, seq: number) => void;
    onDone?: (finalEvent?: { eventType: string; payload: Record<string, unknown>; lastSeq: number }) => void;
    signal?: AbortSignal;
  }) => Promise<{ lastSeq: number; status: string }>;
  resumeStream?: (opts?: {
    afterSeq?: number;
    turnId?: string;
    onEvent?: (eventType: string, payload: Record<string, unknown>, seq: number) => void;
    onDone?: (finalEvent?: { eventType: string; payload: Record<string, unknown>; lastSeq: number }) => void;
    onError?: (err: unknown) => void;
    signal?: AbortSignal;
  }) => { close: () => void; getLastSeq: () => number };
  startCrossReviewStream?: (payload: {
    targetTurnId?: string;
    reviewerHarnessId: string;
    reviewerModel?: string;
    reviewerReasoningEffort?: string;
    perspective?: CrossReviewPerspective;
    instructions?: string;
    onEvent?: (eventType: string, payload: Record<string, unknown>, seq: number) => void;
    onDone?: (finalEvent?: { eventType: string; payload: Record<string, unknown>; lastSeq: number }) => void;
    signal?: AbortSignal;
  }) => Promise<{ lastSeq: number; status: string }>;
  rerunBranch?: (
    branchId: string,
    payload?: {
      turnId?: string;
      instruction?: string;
      refreshSynthesis?: boolean;
      onEvent?: (eventType: string, payload: Record<string, unknown>, seq: number) => void;
      onDone?: (finalEvent?: { eventType: string; payload: Record<string, unknown>; lastSeq: number }) => void;
      signal?: AbortSignal;
    },
  ) => Promise<{ lastSeq: number; status: string }>;
  startTurnStream?: (payload: {
    prompt: string;
    harnessId?: string;
    model?: string;
    reasoningEffort?: string;
    mode?: string;
    deepResearch?: boolean;
    planFirst?: boolean;
    asOf?: string;
    selectedSkills?: string[];
    pinnedSkills?: string[];
    referencedTickers?: ReferencedTickerPayload[];
    referencedMaterials?: ReferencedMaterialPayload[];
    inlineTokens?: InlineTokenPayload[];
    focusSelection?: FocusSelection;
    focusSelections?: FocusSelection[];
    attachments?: string[];
    collaboration?: CollaborationConfig;
    onEvent?: (eventType: string, payload: Record<string, unknown>, seq: number) => void;
    onDone?: (finalEvent?: { eventType: string; payload: Record<string, unknown>; lastSeq: number }) => void;
    signal?: AbortSignal;
  }) => Promise<{ lastSeq: number; status: string; session?: Record<string, unknown> }>;
}
