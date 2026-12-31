/**
 * DataHub Management Center (R8) domain models and API response contracts.
 * Strictly sanitized: never carries or displays secret values.
 */

export type DataHubModuleId =
  | 'overview'
  | 'sources'
  | 'catalog'
  | 'warehouse'
  | 'sync'
  | 'quality'
  | 'routing'
  | 'audit';

export type AvailabilityStatus = 'available' | 'credential_required' | 'qa_only' | 'planned';

export type NotificationSeverity = 'critical' | 'actionable' | 'informational' | 'history';

export type ResearchObjectCategoryId =
  | 'equities'
  | 'funds'
  | 'bonds'
  | 'macro'
  | 'announcements'
  | 'reports'
  | 'news'
  | 'alternative';

export type CatalogPerspective = 'research_object' | 'source';

export interface SourceReadinessData {
  code_exists?: boolean;
  integration_completed?: boolean;
  configured?: boolean;
  dependency_ready?: boolean;
  allowed?: boolean;
  callable?: boolean;
  integration_state?: 'ready' | 'blocked_config' | 'blocked_dependency' | 'disabled' | 'error' | string;
  health?: 'untested' | 'checking' | 'healthy' | 'degraded' | 'unavailable' | string;
  last_checked_at?: string | null;
  failure_code?: string | null;
  duration_ms?: number | null;
}

export interface CatalogSourceItem {
  id: string;
  name: string;
  family?: string;
  source_type?: string;
  description?: string;
  auth_type?: 'none' | 'api_key' | 'account' | 'terminal' | 'local' | string;
  config_keys?: string[];
  dependencies?: string[];
  markets?: string[];
  fee?: 'free' | 'account' | 'possibly_metered' | 'unknown' | string;
  limitations?: string[];
  readiness?: SourceReadinessData;
  secret_configured?: boolean;
  configured?: boolean;
  callable?: boolean;
  probe_status?: string;
  warnings?: string[];
  execution_evidence?: Array<{
    capability?: string;
    status?: string;
    checked_at?: string;
    detail?: string;
  }>;
}

export interface CatalogBindingItem {
  capability_id: string;
  source_id: string;
  datasets?: string[];
  priority?: number;
  markets?: string[];
  assets?: string[];
  coverage?: string;
  implemented?: boolean;
  semantics?: Record<
    string,
    {
      frequencies?: string[] | null;
      adjustments?: string[] | null;
      historical_point_in_time?: boolean | null;
      units?: Record<string, string> | null;
      currency?: string | null;
    }
  >;
}

export interface CatalogCapabilityItem {
  id: string;
  name: string;
  category?: string;
  description?: string;
  tool_id?: string;
  canonical_tools?: string[];
  parameters?: Array<{ name?: string; description?: string; required?: boolean }>;
  fields?: string[];
  markets?: string[];
  assets?: string[];
  source_count?: number;
  callable_source_count?: number;
}

export interface CatalogResponseData {
  summary?: {
    capabilities?: number;
    sources?: number;
    callable_sources?: number;
    needs_configuration?: number;
    unavailable?: number;
  };
  sources?: CatalogSourceItem[];
  capabilities?: CatalogCapabilityItem[];
  bindings?: CatalogBindingItem[];
}

export interface BusinessToolItem {
  name: string;
  title?: string;
  description?: string;
  availability?: AvailabilityStatus | string;
  status?: AvailabilityStatus | string;
  capability_id?: string;
  domain?: string;
  markets?: string[];
  sources?: string[];
  parameters?: Array<{ name?: string; type?: string; required?: boolean }>;
}

export interface BusinessDomainItem {
  id: string;
  name: string;
  description?: string;
  status?: AvailabilityStatus | 'reserved' | string;
  tools?: BusinessToolItem[];
}

export interface ToolsDirectoryResponseData {
  domains?: BusinessDomainItem[];
  total_tools?: number;
}

export interface RecordedFactsProvenance {
  engine: string;
  dataset_version?: string | null;
  as_of?: string | null;
  verified_periods?: string[];
  verified_fact_count?: number;
  fact_identities?: string[];
  source_versions?: string[];
  latest_available_at?: string | null;
  latest_ingested_at?: string | null;
  revision_order?: string;
}

export interface WarehouseStatusData {
  configured?: boolean;
  enabled?: boolean;
  profile_id?: string | null;
  configuration?: {
    host?: string;
    port?: number;
    database?: string;
    username?: string;
    sslmode?: string;
  };
  password_configured?: boolean;
  scope?: string;
  shared_supported?: boolean;
  calendar_ready?: boolean;
  health?: string;
  failure_code?: string | null;
  snapshot_sha256?: string | null;
  recorded_facts?: RecordedFactsProvenance | null;
}

export interface LocalStoreDatasetItem {
  dataset_id: string;
  category: string;
  cadence: string;
  default_source: string;
  adjustment: string;
  frequency: string;
  units_json?: string;
  basis?: string;
  partition_strategy?: string;
  created_at?: string;
  updated_at?: string;
}

export interface LocalStoreWatermarkItem {
  dataset_id: string;
  scope_key: string;
  source: string;
  watermark_date?: string | null;
  watermark_ts?: string | null;
  coverage_start?: string | null;
  coverage_end?: string | null;
  record_count?: number;
  last_run_id?: string | null;
  last_status: string;
  last_error_code?: string | null;
  last_error_message?: string | null;
  last_success_at?: string | null;
  last_attempt_at?: string | null;
  updated_at?: string | null;
}

export interface LocalStoreSyncRunItem {
  run_id: string;
  started_at: string;
  finished_at?: string | null;
  status: string;
  mode: string;
  datasets_attempted?: number;
  datasets_succeeded?: number;
  datasets_degraded?: number;
  datasets_skipped?: number;
  records_inserted?: number;
  records_updated?: number;
  records_unchanged?: number;
  error_code?: string | null;
  error_message?: string | null;
}

export interface LocalStoreGapItem {
  dataset_id: string;
  scope_key: string;
  missing_date: string;
  source: string;
  state: string;
  detected_at?: string;
  resolved_at?: string | null;
  detail?: string | null;
}

export interface AssetCoverageSummaryItem {
  key: string;
  asset_type: string;
  label: string;
  count: number;
  min_date?: string | null;
  max_date?: string | null;
}

export interface LocalStoreStatusData {
  storage_backend?: string;
  workdisk?: {
    root?: string;
    exists?: boolean;
    verified?: boolean;
    manifest_store_id?: string | null;
    error_code?: string | null;
    error_message?: string | null;
  };
  initialized?: boolean;
  datasets?: LocalStoreDatasetItem[];
  watermarks?: LocalStoreWatermarkItem[];
  recent_runs?: LocalStoreSyncRunItem[];
  open_gaps_count?: number;
  asset_coverage_summary?: AssetCoverageSummaryItem[];
  originals?: {
    count?: number;
    raw_bytes?: number;
    compressed_bytes?: number;
    latest_raw_hash?: string | null;
  };
  disk_usage?: {
    originals_bytes?: number;
    partitions_bytes?: number;
    catalog_bytes?: number;
    staging_bytes?: number;
    total_bytes?: number;
  };
  scheduler?: {
    active?: boolean;
    mode?: string;
    schedule_label?: string;
    launchd_jobs?: string[];
    last_tick_at?: string | null;
    in_flight_tasks?: number;
  };
}

export interface ReportWorkflowSummaryItem {
  id: string;
  name?: string;
  status?: string;
  datahub_tools?: string[];
  sources?: string[];
}

export interface CorrectionRegistryEvent {
  correction_id: string;
  scope_key: string;
  dataset_key: string;
  security?: string;
  status: 'matched' | 'unrelated' | 'withdrawn' | 'unknown';
  visible_at?: string | null;
  recorded_at?: string | null;
  source_id?: string | null;
  summary: string;
}

export type QualityIssueKind = 'true_error' | 'market_anomaly' | 'freshness_lag' | 'low_priority';

export interface QualityIssueItem {
  id: string;
  kind: QualityIssueKind;
  severity: 'critical' | 'warning' | 'info';
  /** True when the issue requires user/operator action and counts toward the tab badge. */
  actionable?: boolean;
  /** Optional classification reason for low-priority / non-actionable entries. */
  categoryReason?: 'unconfigured' | 'disabled' | 'low_frequency' | 'metadata' | 'empty';
  datasetId: string;
  scopeKey: string;
  sourceId: string;
  title: string;
  detail: string;
  detectedAt?: string | null;
}

export interface DownstreamImpactItem {
  id: string;
  name: string;
  kind: 'report_workflow' | 'sync_dataset' | 'capability';
  affectedBySource: string;
  severity: 'critical' | 'warning';
  reason: string;
  targetModule: DataHubModuleId;
}

export interface ImpactOverviewSummary {
  dependencyGraphState: 'complete' | 'partial' | 'unknown';
  dependencyGraphNote: string;
  totalSources: number;
  callableSources: number;
  degradedOrUnavailableSources: number;
  needsConfigSources: number;
  totalCapabilities: number;
  readyCapabilities: number;
  openGapsCount: number;
  affectedItems: DownstreamImpactItem[];
  brokenModules: Array<{
    moduleId: DataHubModuleId;
    label: string;
    count: number;
    severity: 'critical' | 'warning';
  }>;
}

export interface DataHubNotificationItem {
  id: string;
  severity: NotificationSeverity;
  title: string;
  detail: string;
  sourceLabel?: string;
  timestamp?: string | null;
  targetModule: DataHubModuleId;
  actionLabel?: string;
}

export interface ResearchObjectEntry {
  categoryId: ResearchObjectCategoryId;
  label: string;
  description: string;
  items: Array<{
    id: string;
    name: string;
    toolId?: string;
    description: string;
    availability: AvailabilityStatus;
    providers: Array<{
      id: string;
      name: string;
      callable: boolean;
      health: string;
      priority: number;
    }>;
    coverage: string;
    freshness: string;
    markets: string[];
    fields: string[];
  }>;
}

export interface SourceCatalogEntry {
  id: string;
  name: string;
  family: string;
  sourceType: string;
  authType: string;
  configured: boolean;
  secretConfigured: boolean;
  callable: boolean;
  integrationState: string;
  health: string;
  fee: string;
  rateQuotaNote: string;
  storageLicenseNote: string;
  markets: string[];
  supportedDomains: string[];
  limitations: string[];
  configKeys: string[];
  lastCheckedAt: string | null;
  durationMs: number | null;
  capabilities: Array<{
    id: string;
    name: string;
    datasets: string[];
    priority: number;
    implemented: boolean;
    coverage: string;
  }>;
}

export interface RoutingPolicyRule {
  domainId: string;
  domainName: string;
  scenarioMode: 'daily_quote' | 'general_research' | 'deep_research' | 'backtest_locked';
  primarySourceId: string;
  fallbackSourceIds: string[];
  allowFallback: boolean;
  availableSourceIds: string[];
  updatedAt?: string | null;
}

export interface RoutingDiffEntry {
  domainId: string;
  domainName: string;
  field: 'primarySourceId' | 'fallbackSourceIds' | 'allowFallback' | 'scenarioMode';
  before: string;
  after: string;
}

export interface AggregatedSyncJob {
  jobId: string;
  datasetId: string;
  category: string;
  cadence: string;
  defaultSource: string;
  lastStatus: string;
  lastSuccessAt: string | null;
  lastAttemptAt: string | null;
  coverageWindow: string;
  recordCount: number;
  retryCount: number;
  paused: boolean;
  inFlight: boolean;
  lastErrorCode: string | null;
}

export interface AuditLogEntry {
  id: string;
  timestamp: string;
  actor: string;
  channel: 'ui' | 'nl_fingpt' | 'scheduler' | 'system';
  category: 'source_change' | 'routing_update' | 'access_denied' | 'correction_event' | 'sync_action';
  target: string;
  outcome: 'allowed' | 'denied' | 'recorded' | 'failed';
  detail: string;
}

export interface SourceComparisonSnapshot {
  sourceId: string;
  sourceName: string;
  callable: boolean;
  health: string;
  schemaSummary: string;
  datasets: string[];
  coverageSummary: string;
  latencyFreshness: string;
  licenseStorage: string;
  sampleValues: string;
  liveSampleNote?: string;
}

export interface ReliabilityHitRateMetrics {
  local_hits: number;
  upstream_calls: number;
  total_requests: number;
  lake_hit_rate: number;
}

export interface ReliabilityHitRateSnapshot extends ReliabilityHitRateMetrics {
  by_capability?: Record<string, ReliabilityHitRateMetrics>;
  by_source?: Record<string, ReliabilityHitRateMetrics>;
  by_capability_source?: Record<
    string,
    ReliabilityHitRateMetrics & { capability: string; source: string }
  >;
}

export interface CircuitBreakerEntrySnapshot {
  state: 'closed' | 'open' | 'half_open' | string;
  available?: boolean;
  failures_in_window?: number;
  total_failures?: number;
  total_successes?: number;
  in_flight_probes?: number;
  open_until?: number;
  remaining_cooldown_seconds?: number;
  last_error?: string | null;
}

export interface DataHubReliabilityData {
  hit_rate?: ReliabilityHitRateSnapshot | null;
  circuit_breakers?: Record<string, CircuitBreakerEntrySnapshot> | null;
}

export interface DataHubCenterInitialData {
  catalog?: CatalogResponseData | null;
  tools?: ToolsDirectoryResponseData | null;
  warehouse?: WarehouseStatusData | null;
  localStore?: LocalStoreStatusData | null;
  gaps?: LocalStoreGapItem[];
  workflows?: ReportWorkflowSummaryItem[];
  corrections?: CorrectionRegistryEvent[];
  auditEntries?: AuditLogEntry[];
  reliability?: DataHubReliabilityData | null;
}
