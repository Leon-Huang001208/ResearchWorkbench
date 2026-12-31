import { memo, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { Button, RefreshButton, StateView, StatusBanner, Tabs } from '../components';
import { withBase } from '../AccountHistoryWorkspace';
import { DataHubTriageBanner } from './DataHubTriageBanner';
import {
  OnboardingWorkspacePanel,
  type OnboardingTaskItem,
} from './OnboardingWorkspacePanel';
import {
  RsiEvolutionPanel,
  type RsiProposal,
  type RsiStatusData,
} from './RsiEvolutionPanel';
import {
  DATAHUB_MODULES,
  aggregateSyncJobs,
  buildDefaultRoutingPolicies,
  buildImpactSummary,
  buildResearchObjectView,
  buildSourceCatalogView,
  buildTriageNotifications,
  classifyQualityIssues,
  countActionableQualityIssues,
  redactPotentialSecrets,
} from './model';
import { AuditLogModule } from './modules/AuditLogModule';
import { CatalogModule } from './modules/CatalogModule';
import { OverviewModule } from './modules/OverviewModule';
import { QualityModule, ReliabilityFinOpsStrip } from './modules/QualityModule';
import { RoutingPolicyModule } from './modules/RoutingPolicyModule';
import { SourcesModule } from './modules/SourcesModule';
import { SyncJobsModule } from './modules/SyncJobsModule';
import { WarehouseModule } from './modules/WarehouseModule';
import type {
  AuditLogEntry,
  CatalogResponseData,
  CatalogSourceItem,
  CorrectionRegistryEvent,
  DataHubCenterInitialData,
  DataHubModuleId,
  DataHubReliabilityData,
  LocalStoreGapItem,
  LocalStoreStatusData,
  ReportWorkflowSummaryItem,
  RoutingDiffEntry,
  RoutingPolicyRule,
  ToolsDirectoryResponseData,
  WarehouseStatusData,
} from './types';
import '../styles/datahub-center.css';

export interface DataHubCenterWorkspaceProps {
  /** Initial active module; defaults to 'overview' standalone or 'sources' when embedded in Settings -> Data. */
  initialModule?: DataHubModuleId;
  /** Optional existing Sources management panel (e.g. DataSourcesSettingsTab / UnifiedBridgeDataSourcesView). */
  sourcesContent?: ReactNode;
  /** Optional connections snapshot passed from parent SettingsWorkbench to seed sources immediately. */
  connectionsSources?: Array<Record<string, unknown>>;
  /** Current account identity & role for shared NL/UI permission disclosure & routing policy edit gates. */
  account?: {
    id?: string;
    username?: string;
    role?: string;
    primary?: boolean;
  } | null;
  /** Optional pre-seeded data (used by deterministic tests or SSR-like hydration). */
  initialData?: DataHubCenterInitialData;
  /** Disable automatic background fetch on mount (useful when initialData is complete in tests). */
  disableAutoFetch?: boolean;
  /** Optional custom fetch implementation. */
  fetcher?: typeof fetch;
  /** Open the AI Autonomous Data-Source Onboarding workspace section initially. */
  initialOnboardingOpen?: boolean;
  /** Optional pre-seeded onboarding tasks for deterministic hydration/tests. */
  initialOnboardingTasks?: OnboardingTaskItem[];
  /** Open the Tool-Contract Self-Evolution (RSI) governance panel initially. */
  initialRsiOpen?: boolean;
  /** Optional pre-seeded RSI status snapshot for deterministic hydration/tests. */
  initialRsiStatus?: RsiStatusData | null;
  /** Optional pre-seeded RSI proposals for deterministic hydration/tests. */
  initialRsiProposals?: RsiProposal[];
}

async function safeFetchJson<T>(
  fetchFn: typeof fetch,
  url: string,
  signal: AbortSignal,
): Promise<T | null> {
  try {
    const res = await fetchFn(url, {
      credentials: 'same-origin',
      cache: 'no-store',
      headers: { Accept: 'application/json' },
      signal,
    });
    if (!res.ok) return null;
    const data = (await res.json()) as T;
    return data && typeof data === 'object' ? data : null;
  } catch {
    return null;
  }
}

function seedCatalogFromConnections(
  connectionsSources?: Array<Record<string, unknown>>,
): CatalogResponseData | null {
  if (!Array.isArray(connectionsSources) || connectionsSources.length === 0) return null;
  const sources: CatalogSourceItem[] = connectionsSources.map((raw) => {
    const id = String(raw.id || '');
    const authType = String(raw.auth_kind || raw.auth_type || 'none');
    const configured = Boolean(raw.configured);
    const callable = Boolean(raw.callable);
    return {
      id,
      name: String(raw.label || raw.name || id),
      auth_type: authType,
      configured,
      secret_configured: Boolean(raw.secret_configured),
      callable,
      probe_status: String(raw.probe_status || 'untested'),
      warnings: Array.isArray(raw.warnings) ? raw.warnings.map(String) : [],
      readiness: {
        configured,
        callable,
        integration_completed: raw.integration_completed !== false,
        integration_state: callable ? 'ready' : configured ? 'ready' : 'blocked_config',
        health: String(raw.probe_status || 'untested'),
      },
    };
  });
  return {
    summary: {
      sources: sources.length,
      callable_sources: sources.filter((s) => s.callable).length,
      needs_configuration: sources.filter((s) => !s.configured && s.auth_type !== 'none').length,
      unavailable: sources.filter((s) => s.probe_status === 'unavailable').length,
      capabilities: 0,
    },
    sources,
    capabilities: [],
    bindings: [],
  };
}

function DataHubCenterWorkspaceImpl({
  initialModule = 'overview',
  sourcesContent,
  connectionsSources,
  account,
  initialData,
  disableAutoFetch = false,
  fetcher,
  initialOnboardingOpen = false,
  initialOnboardingTasks,
  initialRsiOpen = false,
  initialRsiStatus,
  initialRsiProposals,
}: DataHubCenterWorkspaceProps) {
  const [activeModule, setActiveModule] = useState<DataHubModuleId>(initialModule);
  const [onboardingOpen, setOnboardingOpen] = useState<boolean>(initialOnboardingOpen);
  const [rsiOpen, setRsiOpen] = useState<boolean>(initialRsiOpen);
  const [rsiStatus, setRsiStatus] = useState<RsiStatusData | null>(() => initialRsiStatus ?? null);
  const [catalog, setCatalog] = useState<CatalogResponseData | null>(
    () => initialData?.catalog ?? seedCatalogFromConnections(connectionsSources),
  );
  const [toolsDir, setToolsDir] = useState<ToolsDirectoryResponseData | null>(
    () => initialData?.tools ?? null,
  );
  const [warehouse, setWarehouse] = useState<WarehouseStatusData | null>(
    () => initialData?.warehouse ?? null,
  );
  const [localStore, setLocalStore] = useState<LocalStoreStatusData | null>(
    () => initialData?.localStore ?? null,
  );
  const [gaps, setGaps] = useState<LocalStoreGapItem[]>(() => initialData?.gaps ?? []);
  const [workflows, setWorkflows] = useState<ReportWorkflowSummaryItem[] | null>(
    () => initialData?.workflows ?? null,
  );
  const [corrections] = useState<CorrectionRegistryEvent[]>(() => initialData?.corrections ?? []);
  const [reliability, setReliability] = useState<DataHubReliabilityData | null>(
    () => initialData?.reliability ?? null,
  );
  const [loading, setLoading] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [loadError, setLoadError] = useState('');
  const [pausedJobs, setPausedJobs] = useState<Record<string, boolean>>({});
  const [customPolicies, setCustomPolicies] = useState<RoutingPolicyRule[] | null>(null);
  const [auditEntries, setAuditEntries] = useState<AuditLogEntry[]>(() => {
    if (initialData?.auditEntries?.length) return initialData.auditEntries;
    return [
      {
        id: 'audit-init-boundary',
        timestamp: new Date().toISOString(),
        actor: account?.username || 'system',
        channel: 'system',
        category: 'source_change',
        target: 'datahub_center',
        outcome: 'recorded',
        detail: '已加载 DataHub 统一管理中心只读基线；UI 与 FinGPT 自然语言入口共用角色权限边界。',
      },
    ];
  });

  const abortRef = useRef<AbortController | null>(null);
  const hasLoadedOnceRef = useRef(Boolean(initialData?.catalog || connectionsSources?.length));

  // Keep seeded sources synced if parent connectionsSources arrives asynchronously and full catalog not yet fetched
  useEffect(() => {
    if (!catalog && connectionsSources?.length) {
      setCatalog(seedCatalogFromConnections(connectionsSources));
    }
  }, [catalog, connectionsSources]);

  const appendAudit = useCallback((entry: Omit<AuditLogEntry, 'id' | 'timestamp'>) => {
    setAuditEntries((prev) => [
      {
        ...entry,
        id: `audit-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        timestamp: new Date().toISOString(),
        detail: redactPotentialSecrets(entry.detail),
      },
      ...prev,
    ]);
  }, []);

  const loadAll = useCallback(
    async (isManualRefresh = false) => {
      const fetchFn = fetcher || (typeof globalThis.fetch === 'function' ? globalThis.fetch.bind(globalThis) : null);
      if (!fetchFn) return;
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      if (hasLoadedOnceRef.current || isManualRefresh) {
        setRefreshing(true);
      } else {
        setLoading(true);
      }
      setLoadError('');

      try {
        const [catData, toolsData, whData, lsData, wfData, rsiData, relData] = await Promise.all([
          safeFetchJson<CatalogResponseData>(fetchFn, withBase('/api/research/data/catalog'), controller.signal),
          safeFetchJson<ToolsDirectoryResponseData>(fetchFn, withBase('/api/research/data/tools'), controller.signal),
          safeFetchJson<WarehouseStatusData>(fetchFn, withBase('/api/research/data/warehouse'), controller.signal),
          safeFetchJson<LocalStoreStatusData>(
            fetchFn,
            withBase('/api/research/data/local-store/status'),
            controller.signal,
          ),
          safeFetchJson<{ items?: ReportWorkflowSummaryItem[] }>(
            fetchFn,
            withBase('/api/research/report-workflows'),
            controller.signal,
          ),
          safeFetchJson<RsiStatusData>(
            fetchFn,
            withBase('/api/research/datahub/rsi/status'),
            controller.signal,
          ),
          safeFetchJson<DataHubReliabilityData>(
            fetchFn,
            withBase('/api/research/data/reliability'),
            controller.signal,
          ),
        ]);
        if (controller.signal.aborted) return;

        if (catData && Array.isArray(catData.sources)) setCatalog(catData);
        if (toolsData && Array.isArray(toolsData.domains)) setToolsDir(toolsData);
        if (whData && ('configured' in whData || 'enabled' in whData)) setWarehouse(whData);
        if (rsiData && typeof rsiData.total_events === 'number') setRsiStatus(rsiData);
        if (relData && ('hit_rate' in relData || 'circuit_breakers' in relData)) {
          setReliability(relData);
        }
        if (lsData && ('workdisk' in lsData || 'datasets' in lsData || 'initialized' in lsData)) {
          setLocalStore(lsData);
          const openGaps = lsData.open_gaps_count ?? 0;
          const skipUnifiedLakeGapsFanout =
            lsData.storage_backend === 'option_a_unified_lake' && openGaps === 0;
          if (skipUnifiedLakeGapsFanout || openGaps === 0) {
            setGaps([]);
          } else {
            const firstDatasets = (lsData.datasets || []).slice(0, 3);
            if (firstDatasets.length > 0) {
              const gapResponses = await Promise.all(
                firstDatasets.map((ds) =>
                  safeFetchJson<{ items?: LocalStoreGapItem[] }>(
                    fetchFn,
                    withBase(`/api/research/data/local-store/datasets/${encodeURIComponent(ds.dataset_id)}/gaps?limit=50`),
                    controller.signal,
                  ),
                ),
              );
              if (!controller.signal.aborted) {
                setGaps(gapResponses.flatMap((r) => r?.items || []));
              }
            }
          }
        }
        if (wfData && Array.isArray(wfData.items)) {
          setWorkflows(wfData.items);
        }
        hasLoadedOnceRef.current = true;
      } catch (err) {
        if (!controller.signal.aborted) {
          setLoadError(err instanceof Error ? err.message : '加载 DataHub 状态失败');
        }
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false);
          setRefreshing(false);
        }
      }
    },
    [fetcher],
  );

  useEffect(() => {
    if (disableAutoFetch) return;
    void loadAll(false);
    return () => {
      abortRef.current?.abort();
    };
  }, [disableAutoFetch, loadAll]);

  const sourceEntries = useMemo(() => buildSourceCatalogView(catalog, toolsDir), [catalog, toolsDir]);
  const researchObjects = useMemo(
    () => buildResearchObjectView(catalog, toolsDir, localStore),
    [catalog, toolsDir, localStore],
  );
  const impact = useMemo(
    () => buildImpactSummary(catalog, localStore, warehouse, workflows),
    [catalog, localStore, warehouse, workflows],
  );
  const qualityIssues = useMemo(
    () => classifyQualityIssues(catalog, localStore, gaps),
    [catalog, localStore, gaps],
  );
  const syncJobs = useMemo(() => aggregateSyncJobs(localStore, pausedJobs), [localStore, pausedJobs]);
  const defaultPolicies = useMemo(
    () => buildDefaultRoutingPolicies(catalog, toolsDir),
    [catalog, toolsDir],
  );
  const effectivePolicies = customPolicies || defaultPolicies;
  const notifications = useMemo(
    () => buildTriageNotifications(impact, qualityIssues, corrections, auditEntries),
    [impact, qualityIssues, corrections, auditEntries],
  );

  const canEditSharedPolicy = !account || account.role === 'admin' || account.primary === true;

  const handleTogglePauseJob = useCallback(
    (datasetId: string, paused: boolean) => {
      setPausedJobs((prev) => ({ ...prev, [datasetId]: paused }));
      appendAudit({
        actor: account?.username || 'current_user',
        channel: 'ui',
        category: 'sync_action',
        target: datasetId,
        outcome: 'allowed',
        detail: paused
          ? '已暂停后续定时同步计划（在途运行中任务保持执行不中断）。'
          : '已恢复后续定时同步计划。',
      });
    },
    [account?.username, appendAudit],
  );

  const handleTriggerSync = useCallback(
    async ({ datasetId, dryRun }: { datasetId?: string; dryRun: boolean }): Promise<string> => {
      const fetchFn = fetcher || (typeof globalThis.fetch === 'function' ? globalThis.fetch.bind(globalThis) : null);
      if (!fetchFn) {
        throw new Error('当前环境不支持网络请求');
      }
      const res = await fetchFn(withBase('/api/research/data/local-store/sync'), {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'application/json',
          'X-Research-User-Action': '?1',
        },
        body: JSON.stringify({
          datasets: datasetId ? [datasetId] : undefined,
          dry_run: dryRun,
          resume: true,
        }),
      });
      const data = (await res.json().catch(() => ({}))) as {
        status?: string;
        error?: { code?: string; message?: string };
      };
      if (!res.ok) {
        const msg = data.error?.message || `同步请求被拒绝（HTTP ${res.status}）`;
        appendAudit({
          actor: account?.username || 'current_user',
          channel: 'ui',
          category: res.status === 403 ? 'access_denied' : 'sync_action',
          target: datasetId || 'all_datasets',
          outcome: res.status === 403 ? 'denied' : 'failed',
          detail: msg,
        });
        throw new Error(msg);
      }
      const summary = `${dryRun ? '预检完成' : '增量同步已执行'}（状态：${data.status || 'ok'}）`;
      appendAudit({
        actor: account?.username || 'current_user',
        channel: 'ui',
        category: 'sync_action',
        target: datasetId || 'all_datasets',
        outcome: 'allowed',
        detail: summary,
      });
      void loadAll(true);
      return summary;
    },
    [account?.username, appendAudit, fetcher, loadAll],
  );

  const handleCommitPolicies = useCallback(
    (nextPolicies: RoutingPolicyRule[], diffs: RoutingDiffEntry[]) => {
      if (!canEditSharedPolicy) {
        appendAudit({
          actor: account?.username || 'member',
          channel: 'ui',
          category: 'access_denied',
          target: diffs.map((d) => d.domainId).join(','),
          outcome: 'denied',
          detail: `拒绝修改共享选源路由（共 ${diffs.length} 项）：需要管理员权限。`,
        });
        return;
      }
      const nowIso = new Date().toISOString();
      setCustomPolicies(nextPolicies.map((p) => ({ ...p, updatedAt: nowIso })));
      appendAudit({
        actor: account?.username || 'admin',
        channel: 'ui',
        category: 'routing_update',
        target: diffs.map((d) => d.domainId).join(','),
        outcome: 'allowed',
        detail: diffs.map((d) => `${d.domainName}(${d.before} -> ${d.after})`).join('；'),
      });
    },
    [account?.username, appendAudit, canEditSharedPolicy],
  );

  const handleRunSampleProbe = useCallback(
    async (sourceIds: string[]) => {
      const fetchFn = fetcher || (typeof globalThis.fetch === 'function' ? globalThis.fetch.bind(globalThis) : null);
      const out: Record<string, { summary: string; retrievedAt?: string | null }> = {};
      for (const sid of sourceIds) {
        const src = catalog?.sources?.find((s) => s.id === sid);
        if (!fetchFn) {
          out[sid] = {
            summary: `${src?.name || sid}：本地静态元数据对比完成（无在线探测）`,
            retrievedAt: new Date().toISOString(),
          };
          continue;
        }
        try {
          const res = await fetchFn(withBase(`/api/research/data/sources/${encodeURIComponent(sid)}`), {
            credentials: 'same-origin',
            headers: { Accept: 'application/json' },
          });
          if (res.ok) {
            const detail = (await res.json()) as {
              readiness?: { health?: string; callable?: boolean };
              bindings?: Array<{ datasets?: string[] }>;
            };
            const dsCount = (detail.bindings || []).reduce((n, b) => n + (b.datasets?.length || 0), 0);
            out[sid] = {
              summary: `健康=${detail.readiness?.health || 'untested'} · 可调=${detail.readiness?.callable ? '是' : '否'} · 登记数据集 ${dsCount} 项`,
              retrievedAt: new Date().toISOString(),
            };
          } else {
            out[sid] = {
              summary: `只读详情返回 HTTP ${res.status}`,
              retrievedAt: new Date().toISOString(),
            };
          }
        } catch {
          out[sid] = {
            summary: `${src?.name || sid}：只读抽样连接未响应`,
            retrievedAt: new Date().toISOString(),
          };
        }
      }
      return out;
    },
    [catalog, fetcher],
  );

  const actionableQualityCount = useMemo(
    () => countActionableQualityIssues(qualityIssues),
    [qualityIssues],
  );

  const tabItems = useMemo(
    () =>
      DATAHUB_MODULES.map((mod) => {
        let badge: string | number | undefined;
        if (mod.id === 'overview' && impact.affectedItems.length > 0) {
          badge = impact.affectedItems.length;
        } else if (mod.id === 'quality' && actionableQualityCount > 0) {
          badge = actionableQualityCount;
        } else if (mod.id === 'audit' && auditEntries.length > 0) {
          badge = auditEntries.length;
        }
        return {
          value: mod.id,
          label: mod.label,
          badge,
          dataAttrs: { 'data-datahub-tab': mod.id },
        };
      }),
    [impact.affectedItems.length, actionableQualityCount, auditEntries.length],
  );

  const roleLabel = account?.role === 'admin' ? '管理员' : account?.role ? '标准成员' : '当前会话角色';
  const rsiPendingCount = rsiStatus?.pending_proposals_count ?? 0;
  const rsiActiveCount = rsiStatus?.active_rules_count ?? 0;
  const rsiBadgeCount = rsiPendingCount > 0 ? rsiPendingCount : rsiActiveCount;

  return (
    <section
      className="rwb-dhc-root"
      data-datahub-center=""
      data-active-module={activeModule}
      aria-label="DataHub 统一管理中心"
    >
      <div className="rwb-dhc-topbar">
        <div className="rwb-dhc-module-nav" data-datahub-module-nav="">
          <Tabs
            label="DataHub 八大管理模块"
            items={tabItems}
            value={activeModule}
            onChange={(val) => setActiveModule(val as DataHubModuleId)}
            gliding
          />
        </div>
        <div className="rwb-dhc-head-actions">
          <Button
            variant="ghost"
            size="sm"
            pressed={onboardingOpen}
            onClick={() => {
              setOnboardingOpen((prev) => {
                const next = !prev;
                if (next) setRsiOpen(false);
                return next;
              });
            }}
            data-datahub-toggle-onboarding=""
          >
            {onboardingOpen ? '收起 AI 接入' : '+ AI 接入'}
          </Button>
          <Button
            variant="ghost"
            size="sm"
            pressed={rsiOpen}
            onClick={() => {
              setRsiOpen((prev) => {
                const next = !prev;
                if (next) setOnboardingOpen(false);
                return next;
              });
            }}
            data-datahub-toggle-rsi=""
          >
            <span>{rsiOpen ? '收起契约自进化' : '契约自进化'}</span>
            {rsiBadgeCount > 0 ? (
              <span
                className={`rwb-dhc-btn-badge rwb-dhc-num${rsiPendingCount > 0 ? ' is-warning' : ''}`}
                data-datahub-rsi-badge=""
              >
                {rsiBadgeCount}
              </span>
            ) : null}
          </Button>
          <RefreshButton
            size="sm"
            label="刷新"
            loadingLabel="刷新中…"
            loading={refreshing}
            onClick={() => void loadAll(true)}
            data-datahub-refresh=""
          />
        </div>
      </div>

      <DataHubTriageBanner
        notifications={notifications}
        userRole={account?.role}
        username={account?.username}
        onJumpModule={setActiveModule}
      />

      {activeModule !== 'quality' ? (
        <ReliabilityFinOpsStrip reliability={reliability} compact />
      ) : null}

      {rsiOpen ? (
        <div data-datahub-rsi-host="">
          <RsiEvolutionPanel
            initialStatus={rsiStatus ?? initialRsiStatus}
            initialProposals={initialRsiProposals}
            actor={account?.username || 'user'}
            disableAutoFetch={disableAutoFetch}
            fetcher={fetcher}
            onClose={() => setRsiOpen(false)}
            onStatusChange={setRsiStatus}
          />
        </div>
      ) : null}

      {loadError ? (
        <StatusBanner tone="warning" onDismiss={() => setLoadError('')}>
          {loadError}
        </StatusBanner>
      ) : null}

      {loading && !catalog && activeModule !== 'sources' ? (
        <StateView variant="loading" layout="table" title="正在加载 DataHub 状态…" />
      ) : (
        <div data-datahub-active-panel={activeModule}>
          {activeModule === 'overview' ? (
            <OverviewModule impact={impact} onJumpModule={setActiveModule} />
          ) : null}

          {activeModule === 'sources' ? (
            <SourcesModule
              sourceEntries={sourceEntries}
              sourcesContent={sourcesContent}
              onJumpModule={setActiveModule}
            />
          ) : null}

          {activeModule === 'catalog' ? (
            <CatalogModule
              catalog={catalog}
              localStore={localStore}
              researchObjects={researchObjects}
              sourceEntries={sourceEntries}
              onRunSampleProbe={handleRunSampleProbe}
              onJumpModule={setActiveModule}
            />
          ) : null}

          {activeModule === 'warehouse' ? (
            <WarehouseModule warehouse={warehouse} localStore={localStore} />
          ) : null}

          {activeModule === 'sync' ? (
            <SyncJobsModule
              localStore={localStore}
              jobs={syncJobs}
              onTogglePauseJob={handleTogglePauseJob}
              onTriggerSync={handleTriggerSync}
            />
          ) : null}

          {activeModule === 'quality' ? (
            <QualityModule
              issues={qualityIssues}
              corrections={corrections}
              reliability={reliability}
            />
          ) : null}

          {activeModule === 'routing' ? (
            <RoutingPolicyModule
              policies={effectivePolicies}
              canEditSharedPolicy={canEditSharedPolicy}
              onCommitPolicies={handleCommitPolicies}
            />
          ) : null}

          {activeModule === 'audit' ? <AuditLogModule entries={auditEntries} /> : null}
        </div>
      )}

      {onboardingOpen ? (
        <div data-datahub-onboarding-host="">
          <OnboardingWorkspacePanel
            initialTasks={initialOnboardingTasks}
            actor={account?.username || 'admin'}
            disableAutoFetch={disableAutoFetch}
            fetcher={fetcher}
            onClose={() => setOnboardingOpen(false)}
          />
        </div>
      ) : null}

      <p className="rwb-dhc-perm-foot" data-datahub-nl-permission-disclosure="">
        <span>
          FinGPT 自然语言管理与本页共用角色权限（{account?.username ? `${account.username} · ${roleLabel}` : roleLabel}）、审批与审计边界，绝无隐式提权。
        </span>
        <a className="rwb-dhc-link" href="#/fingpt?view=ask">
          前往 FinGPT
        </a>
      </p>
    </section>
  );
}

export const DataHubCenterWorkspace = memo(DataHubCenterWorkspaceImpl);
