import { ResearchDrafts } from './ResearchDrafts';
import { useCallback, useEffect, useRef, useState } from 'react';
import './styles/reports.css';
import {
  ReportDesk,
  type ReportDeskKindFilter,
  type ReportDeskStatusFilter,
  type ReportDeskViewMode,
} from './ReportDesk';
import { ReportCreateModal, type ReportCreatePreset } from './ReportCreateModal';
import { ReportTemplateLibrary } from './ReportTemplateLibrary';
import { ReportStyleRulesPanel } from './ReportStyleRulesPanel';
import type { Period } from './report-editor-api';
import {
  Button,
  GlassModal,
  SegmentedControl,
  StateView,
  StatusBanner,
  Tabs,
} from './components';
import { ShellIcon } from './icons';
import { SafeMarkdown, sanitizeHref } from './workspace-utils';
import type {
  ReportProjectSummary,
  ReportsWorkspaceProps,
} from './workspace-types';
import {
  clearLogicDraftHandoff,
  copyText,
  humanizeReportError,
  mergeReportErrors,
  readLogicDraftHandoff,
  readReportsBasePath,
  slugifyId,
  summarizeLogicDraft,
  toTone,
  type LogicDraftHandoffPayload,
} from './reports/report-workspace-helpers';
import {
  LocalReportsSection,
  SharedReportTemplatesSection,
  TeamReportsSection,
} from './reports/ReportLibraryViews';
import {
  ReportSeriesHistoryView,
  ReportSeriesView,
} from './reports/ReportSeriesView';
import {
  DispatchModal,
  McpGuideModal,
  ReportSeriesSettingsDrawer,
} from './reports/ReportSeriesSettingsDrawer';
import { ReportHandoffInboxModal } from './reports/ReportHandoffInboxModal';
import { ReportCorrectionCenterModal } from './reports/ReportCorrectionCenterModal';

export interface ReportsWorkspaceComponentProps extends ReportsWorkspaceProps {
  onReportAction?: (action: string, payload?: Record<string, unknown>) => void;
}

type ReportsTopSection = 'reports' | 'assets';
type ReportsSourceKind = 'mine' | 'team' | 'local';
type AssetsSubTab = 'templates_rules' | 'viewpoints';
type TemplateRuleFilter = 'packages' | 'smart' | 'team' | 'rules';
type GovernanceDrawerTab = 'production' | 'configuration' | 'governance';

const LEGACY_REPORT_PROJECT_VIEWS = new Set([
  'desk',
  'workflows',
  'library',
  'templates',
  'local',
  'team',
]);

const HOME_VIEW_STORAGE_KEY = 'rwb.reports.home_view_mode';

function readStoredHomeViewMode(): ReportDeskViewMode {
  try {
    const raw = window.localStorage.getItem(HOME_VIEW_STORAGE_KEY);
    if (raw === 'gallery' || raw === 'list') return raw;
  } catch {
    // ignore storage errors
  }
  return 'list';
}

export function ReportsWorkspace(props: ReportsWorkspaceComponentProps) {
  const currentAccount = (
    globalThis as {
      __RWB_ACCOUNT__?: { id?: string; username?: string; role?: string; primary?: boolean };
    }
  ).__RWB_ACCOUNT__;
  const isAdmin = currentAccount?.role === 'admin';
  const legacyViewFromProject =
    props.projectId && LEGACY_REPORT_PROJECT_VIEWS.has(props.projectId) ? props.projectId : null;
  const effectiveProjectId = legacyViewFromProject ? undefined : props.projectId;
  const topView = legacyViewFromProject || props.reportView || (effectiveProjectId ? 'workflows' : 'desk');
  const base = readReportsBasePath();

  const navigateView = (view: string) => {
    window.location.hash = view === 'desk' ? '#/reports' : `#/reports?view=${view}`;
  };

  // Top-level 2-page state (报告 | 模板与复盘) derived from route + local switches
  const isAssetsRoute = topView === 'templates' || (topView === 'library' && props.allowed);
  const topSection: ReportsTopSection = isAssetsRoute ? 'assets' : 'reports';
  const reportSource: ReportsSourceKind =
    topView === 'team'
      ? 'team'
      : topView === 'local' || (topView === 'library' && !props.allowed) || (!props.allowed && topView === 'desk')
        ? 'local'
        : 'mine';

  const [statusFilter, setStatusFilter] = useState<ReportDeskStatusFilter>('all');
  const [kindFilter, setKindFilter] = useState<ReportDeskKindFilter>(() =>
    topView === 'workflows' && !effectiveProjectId ? 'series' : 'all',
  );
  const [homeViewMode, setHomeViewMode] = useState<ReportDeskViewMode>(readStoredHomeViewMode);
  const [searchQuery, setSearchQuery] = useState('');
  const [searchExpanded, setSearchExpanded] = useState(false);
  const [filterMenuOpen, setFilterMenuOpen] = useState(false);
  const [moreMenuOpen, setMoreMenuOpen] = useState(false);
  const searchInputRef = useRef<HTMLInputElement | null>(null);
  const filterMenuRef = useRef<HTMLDivElement | null>(null);
  const moreMenuRef = useRef<HTMLDivElement | null>(null);
  const [deskRefreshTick, setDeskRefreshTick] = useState(0);

  const handleChangeHomeViewMode = useCallback((next: ReportDeskViewMode) => {
    setHomeViewMode(next);
    try {
      window.localStorage.setItem(HOME_VIEW_STORAGE_KEY, next);
    } catch {
      // ignore storage errors
    }
  }, []);

  useEffect(() => {
    if (searchExpanded) {
      requestAnimationFrame(() => searchInputRef.current?.focus());
    }
  }, [searchExpanded]);

  useEffect(() => {
    if (!filterMenuOpen && !moreMenuOpen) return;
    const onDocPointerDown = (event: MouseEvent) => {
      if (
        filterMenuOpen &&
        filterMenuRef.current &&
        event.target instanceof Node &&
        !filterMenuRef.current.contains(event.target)
      ) {
        setFilterMenuOpen(false);
      }
      if (
        moreMenuOpen &&
        moreMenuRef.current &&
        event.target instanceof Node &&
        !moreMenuRef.current.contains(event.target)
      ) {
        setMoreMenuOpen(false);
      }
    };
    const onDocKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setFilterMenuOpen(false);
        setMoreMenuOpen(false);
      }
    };
    document.addEventListener('mousedown', onDocPointerDown);
    document.addEventListener('keydown', onDocKeyDown);
    return () => {
      document.removeEventListener('mousedown', onDocPointerDown);
      document.removeEventListener('keydown', onDocKeyDown);
    };
  }, [filterMenuOpen, moreMenuOpen]);
  const [deskError, setDeskError] = useState<string | null>(null);
  const handleDeskErrorChange = useCallback((nextError: string | null) => {
    setDeskError(nextError);
  }, []);
  const handleUnifiedRetry = useCallback(() => {
    setDeskError(null);
    setDeskRefreshTick((t) => t + 1);
    props.onRefresh?.();
  }, [props.onRefresh]);
  const [deskCounts, setDeskCounts] = useState<{
    all: number;
    todo: number;
    inProgress: number;
    series: number;
    finalized: number;
  }>({ all: 0, todo: 0, inProgress: 0, series: 0, finalized: 0 });
  const handleCountsChange = useCallback(
    (next: { all: number; todo: number; inProgress: number; series: number; finalized: number }) => {
      setDeskCounts((prev) =>
        prev.all === next.all &&
        prev.todo === next.todo &&
        prev.inProgress === next.inProgress &&
        prev.series === next.series &&
        prev.finalized === next.finalized
          ? prev
          : next,
      );
    },
    [],
  );

  const [assetsSubTab, setAssetsSubTab] = useState<AssetsSubTab>(() =>
    topView === 'library' ? 'viewpoints' : 'templates_rules',
  );
  const [templateFilter, setTemplateFilter] = useState<TemplateRuleFilter>('packages');

  // Sync route changes to clean sub-states
  useEffect(() => {
    if (topView === 'templates') setAssetsSubTab('templates_rules');
    else if (topView === 'library' && props.allowed) setAssetsSubTab('viewpoints');
    else if (topView === 'workflows' && !effectiveProjectId) setKindFilter('series');
  }, [topView, effectiveProjectId, props.allowed]);

  useEffect(() => {
    if (topSection !== 'reports' || reportSource !== 'mine' || !props.allowed) {
      setDeskError(null);
    }
  }, [topSection, reportSource, props.allowed]);

  // Modals & Slide-over Governance Drawer
  const [createOpen, setCreateOpen] = useState(false);
  const [deskCreateTick, setDeskCreateTick] = useState(0);
  const [templateCreatePreset, setTemplateCreatePreset] = useState<ReportCreatePreset | null>(null);
  const [dispatchOpen, setDispatchOpen] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<ReportProjectSummary | null>(null);
  const [mcpGuideOpen, setMcpGuideOpen] = useState(false);
  const [governanceOpen, setGovernanceOpen] = useState(false);
  const [governanceTab, setGovernanceTab] = useState<GovernanceDrawerTab>('production');
  const [correctionScanOpen, setCorrectionScanOpen] = useState(false);

  // Auto-open Governance Drawer on `流程规范` when deep-linked to `#/reports/:id?tab=configuration`,
  // and always close the drawer when navigating back out of a project route.
  useEffect(() => {
    if (!effectiveProjectId) {
      setGovernanceOpen(false);
      return;
    }
    if (props.activeTab === 'configuration' && !props.reportEditor) {
      setGovernanceTab('configuration');
      setGovernanceOpen(true);
    } else if (props.activeTab === 'history' && !props.reportEditor) {
      setGovernanceTab('production');
      setGovernanceOpen(true);
    }
  }, [effectiveProjectId, props.activeTab, props.reportEditor]);

  // Incoming Cross-Module Handoff (Logic OS / Strategy / FinGPT / Intel)
  const [logicDraft, setLogicDraft] = useState<LogicDraftHandoffPayload | null>(() =>
    readLogicDraftHandoff(),
  );
  const [logicDraftPreviewOpen, setLogicDraftPreviewOpen] = useState(false);
  const [handoffInboxOpen, setHandoffInboxOpen] = useState(false);

  useEffect(() => {
    const syncLogicDraft = () => {
      const next = readLogicDraftHandoff();
      if (next) setLogicDraft(next);
    };
    syncLogicDraft();
    if (typeof window === 'undefined') return;
    const onHashChange = () => {
      const hash = window.location.hash;
      if (
        hash.startsWith('#/reports') ||
        hash.includes('from=logic') ||
        hash.includes('from=strategy') ||
        hash.includes('from=fingpt') ||
        hash.includes('from=intel')
      ) {
        syncLogicDraft();
      }
    };
    window.addEventListener('hashchange', onHashChange);
    return () => window.removeEventListener('hashchange', onHashChange);
  }, []);

  const dismissLogicDraft = () => {
    setLogicDraft(null);
    setLogicDraftPreviewOpen(false);
    setHandoffInboxOpen(false);
    clearLogicDraftHandoff();
  };

  const applyLogicDraftToCreate = () => {
    if (!logicDraft) return;
    if (props.allowed) {
      setHandoffInboxOpen(true);
    } else {
      setLogicDraftPreviewOpen(true);
    }
  };

  const allItems = props.allItems?.length ? props.allItems : props.items;
  const detail = props.detail;

  const handleQuickCreateSeries = props.onQuickCreate
    ? async (name: string, cadence?: string) => {
        const id = slugifyId(name) || `report-${Date.now().toString(36)}`;
        const schedule =
          cadence && cadence !== 'ad_hoc'
            ? {
                kind: cadence === 'biweekly' ? 'weekly' : cadence === 'quarterly' ? 'monthly' : cadence,
                enabled: false,
                dispatch_mode: 'mcp_pull',
              }
            : null;
        await props.onQuickCreate?.({ workflow_id: id, name, schedule });
      }
    : undefined;

  const copyWorkflowBrief = async () => {
    if (!detail) return;
    const brief = await props.onFetchBrief?.(detail.id, props.selectedRunId);
    if (brief?.clipboard_prompt) {
      await copyText(brief.clipboard_prompt, '报告生产任务包');
    }
  };

  const handleOpenCreate = () => {
    if (topSection === 'reports' && reportSource === 'mine' && props.allowed) {
      setDeskCreateTick((n) => n + 1);
    } else {
      setCreateOpen(true);
    }
  };

  const handleOpenGovernance = useCallback(
    (workflowId: string, runId?: string) => {
      if (workflowId && workflowId !== detail?.id) {
        props.onSelectProject?.(workflowId);
      }
      if (runId && runId !== props.selectedRunId) {
        props.onSelectRun?.(runId);
      }
      setGovernanceTab('production');
      setGovernanceOpen(true);
    },
    [detail?.id, props],
  );

  const handleTriggerFromStudio = useCallback(
    (workflowId: string) => {
      if (workflowId && workflowId !== detail?.id) {
        props.onSelectProject?.(workflowId);
      }
      setDispatchOpen(true);
    },
    [detail?.id, props],
  );

  const activeSummary = detail ? allItems.find((it) => it.id === detail.id) || null : null;

  // Slide-over `⚙ 流程与治理` Drawer (shared by Studio + deep-link configuration)
  const governanceDrawer = detail ? (
    <GlassModal
      open={governanceOpen && Boolean(effectiveProjectId)}
      drawer
      size="lg"
      title={
        <span className="rwb-rep-gov-drawer-title">
          <span>流程与治理 · {detail.name}</span>
          {detail.currentVersion ? (
            <span className="rwb-muted-sm rwb-mono-num">v{detail.currentVersion}</span>
          ) : null}
        </span>
      }
      onClose={() => setGovernanceOpen(false)}
    >
      <div className="rwb-stack-md" data-report-governance-drawer="">
        <div className="rwb-rep-gov-drawer-head">
          <SegmentedControl
            label="流程与治理栏目"
            hideLegend
            size="sm"
            value={governanceTab}
            options={[
              { value: 'production', label: '当期与派发' },
              { value: 'configuration', label: '流程规范' },
              { value: 'governance', label: '高级治理' },
            ]}
            onChange={(val) => setGovernanceTab(val as GovernanceDrawerTab)}
          />
          <div className="rwb-action-row">
            <Button
              size="sm"
              variant="primary"
              data-report-trigger=""
              disabled={props.busy || props.loading || !detail.ready}
              onClick={() => setDispatchOpen(true)}
            >
              <span>派发本期</span>
            </Button>
            <details className="rwb-rep-overflow" data-report-series-overflow="">
              <summary
                className="rwb-rep-overflow-btn"
                aria-label="更多系列操作"
                data-tooltip="更多操作"
              >
                <ShellIcon name="more" />
              </summary>
              <div className="rwb-rep-overflow-menu" role="menu" aria-label="系列操作">
                <button
                  type="button"
                  role="menuitem"
                  className="rwb-rep-overflow-item"
                  onClick={(e) => {
                    e.currentTarget.closest('details')?.removeAttribute('open');
                    setMcpGuideOpen(true);
                  }}
                >
                  <ShellIcon name="terminal" />
                  <span>MCP 接入</span>
                </button>
                <button
                  type="button"
                  role="menuitem"
                  className="rwb-rep-overflow-item"
                  disabled={props.busy}
                  onClick={(e) => {
                    e.currentTarget.closest('details')?.removeAttribute('open');
                    void copyWorkflowBrief();
                  }}
                >
                  <ShellIcon name="copy" />
                  <span>复制任务包</span>
                </button>
                <button
                  type="button"
                  role="menuitem"
                  className="rwb-rep-overflow-item"
                  data-refresh-report-workspace=""
                  disabled={props.busy || props.loading}
                  onClick={(e) => {
                    e.currentTarget.closest('details')?.removeAttribute('open');
                    props.onRefresh?.();
                  }}
                >
                  <ShellIcon name="refresh" />
                  <span>刷新状态</span>
                </button>
                {activeSummary && props.onDeleteWorkflow ? (
                  <button
                    type="button"
                    role="menuitem"
                    className="rwb-rep-overflow-item is-danger"
                    disabled={props.busy}
                    onClick={(e) => {
                      e.currentTarget.closest('details')?.removeAttribute('open');
                      setDeleteTarget(activeSummary);
                    }}
                  >
                    <ShellIcon name="trash" />
                    <span>删除系列</span>
                  </button>
                ) : null}
              </div>
            </details>
          </div>
        </div>

        {governanceTab === 'production' ? (
          <div className="rwb-stack-lg">
            <ReportSeriesView
              detail={detail}
              selectedRunId={props.selectedRunId}
              busy={props.busy}
              initialBodyView="overview"
              omitGovernanceTab
              onJumpToGovernance={() => setGovernanceTab('governance')}
              onSelectRun={props.onSelectRun}
              onCancelRun={props.onCancelRun}
              onUploadArtifact={props.onUploadArtifact}
              onReviewRun={props.onReviewRun}
              onFetchBrief={props.onFetchBrief}
              onOpenDispatch={() => setDispatchOpen(true)}
            />
            {detail.runs.length > 0 || detail.historicalArtifacts.length > 0 ? (
              <ReportSeriesHistoryView
                detail={detail}
                busy={props.busy}
                onSelectRun={props.onSelectRun}
                onCancelRun={props.onCancelRun}
              />
            ) : null}
          </div>
        ) : governanceTab === 'configuration' ? (
          <ReportSeriesSettingsDrawer
            detail={detail}
            busy={props.busy}
            onSaveSchedule={props.onSaveSchedule}
            onSaveSpec={props.onSaveSpec}
            onUploadTemplate={props.onUploadTemplate}
          />
        ) : (
          <ReportSeriesView
            detail={detail}
            selectedRunId={props.selectedRunId}
            busy={props.busy}
            initialBodyView="governance"
            hideViewSwitcher
            onSelectRun={props.onSelectRun}
            onCancelRun={props.onCancelRun}
            onUploadArtifact={props.onUploadArtifact}
            onReviewRun={props.onReviewRun}
            onFetchBrief={props.onFetchBrief}
            onOpenDispatch={() => setDispatchOpen(true)}
          />
        )}
      </div>
    </GlassModal>
  ) : null;

  const sharedModals = (
    <>
      {governanceDrawer}
      {detail ? (
        <DispatchModal
          open={dispatchOpen}
          projectName={detail.name}
          defaultWebhookUrl={detail.schedule.webhookUrl}
          busy={props.busy}
          onClose={() => setDispatchOpen(false)}
          onConfirm={(payload) => props.onDispatchHarness?.(detail.id, payload)}
        />
      ) : null}
      <McpGuideModal open={mcpGuideOpen} onClose={() => setMcpGuideOpen(false)} />
      <GlassModal
        open={Boolean(deleteTarget)}
        size="sm"
        title="删除固定报告"
        onClose={() => {
          if (!props.busy) setDeleteTarget(null);
        }}
        footer={
          <>
            <Button
              variant="ghost"
              size="sm"
              disabled={props.busy}
              onClick={() => setDeleteTarget(null)}
            >
              取消
            </Button>
            <Button
              variant="danger"
              size="sm"
              data-confirm-delete-report=""
              disabled={props.busy}
              onClick={async () => {
                if (!deleteTarget) return;
                const target = deleteTarget;
                const res = await props.onDeleteWorkflow?.(target.id, target.name);
                if (res) {
                  setDeleteTarget(null);
                  setGovernanceOpen(false);
                }
              }}
            >
              删除
            </Button>
          </>
        }
      >
        {deleteTarget ? (
          <div className="rwb-rep-delete-confirm">
            <p className="rwb-rep-delete-title">确定删除「{deleteTarget.name}」？</p>
            <p className="rwb-muted-sm">
              将同时移除该报告的规范草稿、历史版本与运行记录，此操作不可撤销。
            </p>
          </div>
        ) : null}
      </GlassModal>
    </>
  );

  // Deduplicated, human-readable Chinese error (merges workspace + desk period errors into ONE banner)
  const errorNoticeTexts = (props.notices || [])
    .filter((n) => toTone(n.tone) === 'danger' && n.text)
    .map((n) => n.text);
  const unifiedError = mergeReportErrors([props.error, deskError, ...errorNoticeTexts]);
  const nonDangerNotices = (props.notices || []).filter((n) => toTone(n.tone) !== 'danger');

  // 1-HOP DIRECT TO STUDIO: both explicit `view=edit` and `#/reports/:projectId` open Studio directly!
  const knownInProjects = Boolean(
    effectiveProjectId && allItems.some((item) => item.id === effectiveProjectId),
  );
  const missingRequestedProject = Boolean(
    effectiveProjectId &&
      !props.loading &&
      !props.reportEditor &&
      !knownInProjects &&
      detail !== undefined &&
      (!detail || detail.id !== effectiveProjectId),
  );
  const directStudioActive = Boolean(
    props.allowed &&
      !props.invalid &&
      !missingRequestedProject &&
      (props.reportEditor || Boolean(effectiveProjectId)),
  );

  if (directStudioActive) {
    return (
      <section
        className="report-workspace rwb-reports-workspace rwb-rep-editor-root"
        data-rwb-react-reports="true"
        data-report-workspace=""
        aria-label="研报文档工作室"
      >
        {unifiedError ? (
          <StatusBanner
            tone="danger"
            data-report-error-banner=""
            actions={
              <Button size="sm" data-refresh-report-workspace="" onClick={handleUnifiedRetry}>
                重试
              </Button>
            }
          >
            {unifiedError}
          </StatusBanner>
        ) : null}
        <ReportDesk
          projects={allItems}
          studioMode
          suppressErrorBanner
          onErrorChange={handleDeskErrorChange}
          editorId={props.selectedRunId}
          projectId={effectiveProjectId}
          refreshTick={deskRefreshTick}
          base={base}
          refresh={props.onRefresh}
          onOpenGovernance={handleOpenGovernance}
          onTriggerPeriod={detail ? handleTriggerFromStudio : undefined}
          onQuickCreateSeries={handleQuickCreateSeries}
        />
        {props.allowed && (
        <ReportCorrectionCenterModal
          open={correctionScanOpen}
          api={`${base}/api/research`}
          onClose={() => setCorrectionScanOpen(false)}
          onApplied={() => {
            setDeskRefreshTick((t) => t + 1);
            props.onRefresh?.();
          }}
          onDerivedRevision={(newRunId, workflowId) => {
            setCorrectionScanOpen(false);
            props.onRefresh?.();
            const params = new URLSearchParams({ run: newRunId, tab: 'production', view: 'edit' });
            window.location.hash = `#/reports/${encodeURIComponent(workflowId)}?${params.toString()}`;
          }}
          onJumpToDelivery={(runId, workflowId) => {
            setCorrectionScanOpen(false);
            const params = new URLSearchParams({ run: runId, tab: 'production', view: 'edit' });
            window.location.hash = `#/reports/${encodeURIComponent(workflowId)}?${params.toString()}`;
          }}
        />
      )}

      {sharedModals}
      </section>
    );
  }

  const noticeNodes = (
    <>
      {nonDangerNotices.map((n, idx) => (
        <StatusBanner key={n.id || `rep-notice-${idx}`} tone={toTone(n.tone)}>
          {toTone(n.tone) === 'warning' && /\b[a-z]+(?:_[a-z0-9]+)+\b/i.test(n.text)
            ? humanizeReportError(n.text).message
            : n.text}
        </StatusBanner>
      ))}
      {unifiedError ? (
        <StatusBanner
          tone="danger"
          data-report-error-banner=""
          actions={
            <Button size="sm" data-refresh-report-workspace="" onClick={handleUnifiedRetry}>
              重试
            </Button>
          }
        >
          {unifiedError}
        </StatusBanner>
      ) : null}
    </>
  );

  const isStrategyDraft = logicDraft?.source === 'strategy_workbench';
  const draftSourceAttr =
    logicDraft?.source === 'strategy_workbench'
      ? 'strategy_workbench'
      : logicDraft?.source === 'fingpt'
        ? 'fingpt'
        : logicDraft?.source === 'intel'
          ? 'intel'
          : 'logic_os';
  const draftBannerTitle = isStrategyDraft
    ? `来自策略工作台的配置周报草稿：${logicDraft?.title ?? ''}`
    : logicDraft?.source === 'fingpt'
      ? `来自 FinGPT 的研究草稿：${logicDraft.title}`
      : logicDraft?.source === 'intel'
        ? `来自情报模块的研报草稿：${logicDraft.title}`
        : `已带入逻辑草稿：${logicDraft?.title ?? ''}`;

  const logicDraftBanner = logicDraft ? (
    <StatusBanner
      tone="info"
      title={draftBannerTitle}
      data-logic-draft-banner=""
      data-draft-source={draftSourceAttr}
      onDismiss={dismissLogicDraft}
      dismissLabel="关闭草稿提示"
      actions={
        <div className="rwb-action-row">
          <Button
            size="sm"
            variant="ghost"
            data-logic-draft-preview-btn=""
            onClick={() => setLogicDraftPreviewOpen(true)}
          >
            <ShellIcon name="eye" />
            <span>预览草稿</span>
          </Button>
          <Button
            size="sm"
            variant="ghost"
            data-logic-draft-copy=""
            onClick={() =>
              void copyText(
                logicDraft.markdown || logicDraft.content || logicDraft.title,
                isStrategyDraft ? '配置周报草稿全文' : '逻辑草稿全文',
              )
            }
          >
            <ShellIcon name="copy" />
            <span>复制草稿全文</span>
          </Button>
          <Button
            size="sm"
            variant="ghost"
            data-logic-draft-apply=""
            onClick={applyLogicDraftToCreate}
          >
            <ShellIcon name="document" />
            <span>{props.allowed ? '预览并正式落稿' : '填入新建报告'}</span>
          </Button>
        </div>
      }
    >
      {summarizeLogicDraft(logicDraft)}
    </StatusBanner>
  ) : null;

  let mainContent: React.ReactNode;

  if (props.invalid) {
    mainContent = (
      <div className="rwb-rd-shell rwb-stack-md">
        <StateView
          variant="empty"
          title="报告地址无效"
          action={
            <Button size="sm" variant="secondary" onClick={() => navigateView('desk')}>
              返回全部报告
            </Button>
          }
        >
          <p>请返回报告列表重新选择报告或定期系列。</p>
        </StateView>
      </div>
    );
  } else if (!props.allowed && topView === 'workflows') {
    mainContent = (
      <div className="rwb-rd-shell rwb-stack-md">
        <StateView variant="empty" title="暂无报告工作流管理权限">
          <p>当前账户没有固定报告工作流权限。</p>
        </StateView>
      </div>
    );
  } else if (missingRequestedProject) {
    mainContent = (
      <div className="rwb-rd-shell rwb-stack-md">
        {noticeNodes}
        <StateView
          variant="empty"
          title="报告项目不存在或不可访问"
          action={
            <Button size="sm" variant="secondary" onClick={() => navigateView('desk')}>
              返回全部报告
            </Button>
          }
        />
      </div>
    );
  } else if (topSection === 'assets') {
    if (assetsSubTab === 'viewpoints' && props.allowed) {
      mainContent = (
        <div className="rwb-rd-centered">
          <ReportDesk
            projects={allItems}
            library
            hideHeader
            base={base}
            refresh={props.onRefresh}
          />
        </div>
      );
    } else if (templateFilter === 'rules' && props.allowed) {
      mainContent = (
        <div className="rwb-rd-centered" aria-label="风格与长期规则">
          <ReportStyleRulesPanel base={base} />
        </div>
      );
    } else {
      const showTeamOnly = !props.allowed || templateFilter === 'team';
      const activeTemplateTab: 'packages' | 'smart' | 'team' =
        templateFilter === 'team' ? 'team' : templateFilter === 'smart' ? 'smart' : 'packages';
      mainContent = (
        <div className="rwb-rd-centered" aria-label="通用模板库">
          {props.allowed ? (
            <div className="rwb-rep-assets-bar">
              <SegmentedControl
                label="模板类型"
                hideLegend
                size="sm"
                value={activeTemplateTab}
                onChange={(val) => setTemplateFilter(val as TemplateRuleFilter)}
                options={[
                  { value: 'packages', label: '母版与底稿' },
                  { value: 'smart', label: '智能提取' },
                  { value: 'team', label: '团队共享' },
                ]}
              />
            </div>
          ) : null}

          {!showTeamOnly ? (
            <ReportTemplateLibrary
              base={base}
              projects={allItems}
              externalView={activeTemplateTab === 'smart' ? 'smart' : 'packages'}
              hideViewSwitch
              onCreatedDraft={(created: Period) => {
                props.onRefresh?.();
                const params = new URLSearchParams({ run: created.id, tab: 'production', view: 'edit' });
                window.location.hash = `#/reports/${encodeURIComponent(created.workflow)}?${params.toString()}`;
              }}
            />
          ) : (
            <div className="rwb-stack-md" aria-label="智能模板库 · 团队只读模板">
              <SharedReportTemplatesSection
                isAdmin={isAdmin}
                canCreate={props.allowed}
                onUseTemplate={(tpl) =>
                  setTemplateCreatePreset({
                    mode: 'template',
                    templateId: tpl.id,
                    templateTitle: tpl.title,
                    templateContent: tpl.content,
                  })
                }
              />
            </div>
          )}
        </div>
      );
    }
  } else if (reportSource === 'team') {
    mainContent = (
      <div className="rwb-rd-shell rwb-stack-md">
        <TeamReportsSection
          isAdmin={isAdmin}
          currentUserId={currentAccount?.id}
          currentUsername={currentAccount?.username}
        />
      </div>
    );
  } else if (reportSource === 'local' || !props.allowed) {
    mainContent = (
      <div className="rwb-rd-shell rwb-stack-md">
        <ResearchDrafts entry="reports">
          <LocalReportsSection onPublishedToTeam={() => navigateView('team')} />
        </ResearchDrafts>
      </div>
    );
  } else {
    mainContent = (
      <div className="rwb-stack-md">
        {noticeNodes}
        <ReportDesk
          projects={allItems}
          hideHeader
          suppressErrorBanner
          onErrorChange={handleDeskErrorChange}
          statusFilter={statusFilter}
          kindFilter={kindFilter}
          viewMode={homeViewMode}
          externalQuery={searchQuery}
          refreshTick={deskRefreshTick}
          base={base}
          refresh={props.onRefresh}
          externalCreateTrigger={deskCreateTick}
          onCountsChange={handleCountsChange}
          onOpenGovernance={handleOpenGovernance}
          onTriggerPeriod={handleTriggerFromStudio}
          onQuickCreateSeries={handleQuickCreateSeries}
        />
      </div>
    );
  }

  return (
    <section
      className="report-workspace rwb-reports-workspace"
      data-rwb-react-reports="true"
      data-report-workspace=""
      aria-label="研报工作空间"
    >
      {/* Ultra-minimal edge-to-edge top bar (4-5 controls max; aligned with UI_STANDARDS) */}
      <header
        className="rwb-rep-top-bar rwb-sticky-page-head"
        data-report-top-bar=""
        data-report-nav-shell=""
        aria-label="报告顶栏"
      >
        <div className="rwb-rep-top-left">
          {topSection === 'reports' ? (
            reportSource === 'mine' && props.allowed ? (
              <div
                className="rwb-rep-status-tabs"
                role="group"
                aria-label="报告状态筛选"
                data-report-status-tabs=""
              >
                {(
                  [
                    ['all', '全部', deskCounts.all],
                    ['todo', '待处理', deskCounts.todo],
                    ['in_progress', '进行中', deskCounts.inProgress],
                    ['finalized', '已定稿', deskCounts.finalized],
                  ] as Array<[ReportDeskStatusFilter, string, number]>
                ).map(([val, label, count]) => (
                  <button
                    key={val}
                    type="button"
                    aria-pressed={statusFilter === val}
                    className={`rwb-rep-status-tab${statusFilter === val ? ' is-active' : ''}`}
                    data-filter-status={val}
                    onClick={() => setStatusFilter(val)}
                  >
                    <span>{label}</span>
                    <span className="rwb-rep-status-tab-count">{count}</span>
                  </button>
                ))}
              </div>
            ) : (
              <span className="rwb-rep-top-title" data-report-home-title="">
                {reportSource === 'team' ? '团队报告' : reportSource === 'local' ? '本机报告' : '报告'}
              </span>
            )
          ) : (
            <>
              <button
                type="button"
                className="rwb-rep-top-ghost-btn"
                data-report-back-home=""
                onClick={() => navigateView('desk')}
              >
                <ShellIcon name="arrowLeft" />
                <span>报告</span>
              </button>
              <span className="rwb-rep-top-sep" aria-hidden="true" />
              <Tabs
                label="工具库栏目"
                gliding
                value={
                  assetsSubTab === 'viewpoints'
                    ? 'viewpoints'
                    : templateFilter === 'rules'
                      ? 'rules'
                      : 'templates'
                }
                onChange={(next) => {
                  if (next === 'viewpoints') {
                    setAssetsSubTab('viewpoints');
                    navigateView('library');
                  } else if (next === 'rules') {
                    setAssetsSubTab('templates_rules');
                    setTemplateFilter('rules');
                    navigateView('templates');
                  } else {
                    setAssetsSubTab('templates_rules');
                    setTemplateFilter('packages');
                    navigateView('templates');
                  }
                }}
                items={[
                  { value: 'templates', label: '通用模板' },
                  ...(props.allowed ? [{ value: 'rules', label: '写作规则' }] : []),
                  ...(props.allowed ? [{ value: 'viewpoints', label: '观点复盘' }] : []),
                ]}
              />
            </>
          )}
        </div>

        <div className="rwb-rep-top-right">
          {topSection === 'reports' && reportSource === 'mine' && props.allowed ? (
            <div className={`rwb-rep-search-wrap${searchExpanded || searchQuery ? ' is-open' : ''}`}>
              {searchExpanded || searchQuery ? (
                <div className="rwb-rep-search-input-box">
                  <input
                    ref={searchInputRef}
                    type="search"
                    className="rwb-rd-search-input rwb-rep-top-search"
                    aria-label="搜索报告和期次"
                    placeholder="搜索报告或期次..."
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    onBlur={() => {
                      if (!searchQuery.trim()) setSearchExpanded(false);
                    }}
                    onKeyDown={(e) => {
                      if (e.key === 'Escape') {
                        if (searchQuery) {
                          setSearchQuery('');
                        } else {
                          setSearchExpanded(false);
                        }
                      }
                    }}
                  />
                  <button
                    type="button"
                    className="rwb-rep-search-clear"
                    aria-label="关闭搜索"
                    onMouseDown={(e) => e.preventDefault()}
                    onClick={() => {
                      setSearchQuery('');
                      setSearchExpanded(false);
                    }}
                  >
                    <ShellIcon name="close" />
                  </button>
                </div>
              ) : (
                <button
                  type="button"
                  className="rwb-rep-top-ghost-btn"
                  data-report-search-trigger=""
                  aria-label="搜索报告和期次"
                  onClick={() => setSearchExpanded(true)}
                >
                  <ShellIcon name="search" />
                  <span>搜索</span>
                </button>
              )}
            </div>
          ) : null}

          {topSection === 'reports' ? (
            <div
              ref={filterMenuRef}
              className="rwb-rep-filter-menu"
              data-report-filter-menu=""
            >
              <button
                type="button"
                className={`rwb-rep-top-ghost-btn rwb-rep-filter-trigger${
                  filterMenuOpen || kindFilter !== 'all' || reportSource !== 'mine' ? ' is-filtered' : ''
                }`}
                aria-label="筛选范围与类型"
                aria-expanded={filterMenuOpen}
                aria-haspopup="menu"
                data-report-filter-trigger=""
                onClick={() => setFilterMenuOpen((open) => !open)}
              >
                <ShellIcon name="listFilter" />
                <span>
                  {reportSource === 'team'
                    ? '团队'
                    : reportSource === 'local'
                      ? '本机'
                      : kindFilter === 'series'
                        ? '定期系列'
                        : kindFilter === 'standalone'
                          ? '专题报告'
                          : '筛选'}
                </span>
                <span className={`rwb-rep-filter-chevron${filterMenuOpen ? ' is-open' : ''}`} aria-hidden="true">
                  <ShellIcon name="chevronDown" />
                </span>
              </button>
              {filterMenuOpen ? (
                <div className="rwb-rep-filter-popover" role="menu" aria-label="筛选范围与类型">
                  {reportSource === 'mine' && props.allowed ? (
                    <div className="rwb-rep-filter-section">
                      <div className="rwb-rep-filter-label">类型</div>
                      {(
                        [
                          ['all', '全部类型', deskCounts.all],
                          ['series', '定期系列', deskCounts.series],
                          ['standalone', '专题报告', Math.max(0, deskCounts.all - deskCounts.series)],
                        ] as Array<[ReportDeskKindFilter, string, number]>
                      ).map(([val, label, count]) => (
                        <button
                          key={val}
                          type="button"
                          role="menuitemradio"
                          aria-checked={kindFilter === val}
                          className={`rwb-rep-filter-option${kindFilter === val ? ' is-active' : ''}`}
                          data-filter-kind={val}
                          onClick={() => {
                            setKindFilter(val);
                            setFilterMenuOpen(false);
                          }}
                        >
                          <span>{label}</span>
                          <span className="rwb-rep-filter-count">{count}</span>
                        </button>
                      ))}
                    </div>
                  ) : null}

                  <div className="rwb-rep-filter-section" data-report-source-select="">
                    <div className="rwb-rep-filter-label">范围</div>
                    {(
                      (props.allowed
                        ? [
                            ['mine', '我的'],
                            ['team', '团队'],
                            ['local', '本机'],
                          ]
                        : [
                            ['local', '本机'],
                            ['team', '团队'],
                          ]) as Array<[ReportsSourceKind, string]>
                    ).map(([val, label]) => (
                      <button
                        key={val}
                        type="button"
                        role="menuitemradio"
                        aria-checked={reportSource === val}
                        className={`rwb-rep-filter-option${reportSource === val ? ' is-active' : ''}`}
                        data-filter-source={val}
                        onClick={() => {
                          setFilterMenuOpen(false);
                          if (val === 'team') navigateView('team');
                          else if (val === 'local') navigateView('local');
                          else navigateView('desk');
                        }}
                      >
                        <span>{label}</span>
                      </button>
                    ))}
                  </div>
                </div>
              ) : null}
            </div>
          ) : null}

          {topSection === 'reports' && reportSource === 'mine' && props.allowed ? (
            <div
              className="rwb-rep-view-toggle"
              role="group"
              aria-label="报告视图切换"
              data-report-view-toggle=""
            >
              <button
                type="button"
                className={`rwb-rep-view-btn${homeViewMode === 'list' ? ' is-active' : ''}`}
                aria-label="极简列表视图"
                aria-pressed={homeViewMode === 'list'}
                data-tooltip="列表视图"
                data-view-mode="list"
                onClick={() => handleChangeHomeViewMode('list')}
              >
                <ShellIcon name="listChecks" />
              </button>
              <button
                type="button"
                className={`rwb-rep-view-btn${homeViewMode === 'gallery' ? ' is-active' : ''}`}
                aria-label="卡片画廊视图"
                aria-pressed={homeViewMode === 'gallery'}
                data-tooltip="卡片画廊"
                data-view-mode="gallery"
                onClick={() => handleChangeHomeViewMode('gallery')}
              >
                <ShellIcon name="grid" />
              </button>
            </div>
          ) : null}

          {topSection === 'reports' ? (
            <div
              ref={moreMenuRef}
              className="rwb-rep-filter-menu"
              data-report-more-menu=""
            >
              <button
                type="button"
                className={`rwb-rep-top-ghost-btn rwb-rep-top-icon-btn${moreMenuOpen ? ' is-filtered' : ''}`}
                aria-label="更多工具"
                aria-expanded={moreMenuOpen}
                aria-haspopup="menu"
                data-tooltip="模板、规则与复盘"
                data-report-more-trigger=""
                onClick={() => {
                  setFilterMenuOpen(false);
                  setMoreMenuOpen((open) => !open);
                }}
              >
                <ShellIcon name="more" />
              </button>
              {moreMenuOpen ? (
                <div className="rwb-rep-filter-popover" role="menu" aria-label="报告工具库">
                  <div className="rwb-rep-filter-section">
                    <div className="rwb-rep-filter-label">工具库</div>
                    <button
                      type="button"
                      role="menuitem"
                      className="rwb-rep-filter-option"
                      data-open-report-templates=""
                      onClick={() => {
                        setMoreMenuOpen(false);
                        setAssetsSubTab('templates_rules');
                        setTemplateFilter(props.allowed ? 'packages' : 'team');
                        navigateView('templates');
                      }}
                    >
                      <span>通用模板库</span>
                    </button>
                    {props.allowed ? (
                      <>
                        <button
                          type="button"
                          role="menuitem"
                          className="rwb-rep-filter-option"
                          data-open-report-rules=""
                          onClick={() => {
                            setMoreMenuOpen(false);
                            setAssetsSubTab('templates_rules');
                            setTemplateFilter('rules');
                            navigateView('templates');
                          }}
                        >
                          <span>全局写作规则</span>
                        </button>
                        <button
                          type="button"
                          role="menuitem"
                          className="rwb-rep-filter-option"
                          data-open-report-viewpoints=""
                          onClick={() => {
                            setMoreMenuOpen(false);
                            setAssetsSubTab('viewpoints');
                            navigateView('library');
                          }}
                        >
                          <span>历史观点复盘</span>
                        </button>
                      </>
                    ) : null}
                  </div>
                  {reportSource === 'mine' && props.allowed ? (
                    <div className="rwb-rep-filter-section">
                      <button
                        type="button"
                        role="menuitem"
                        className="rwb-rep-filter-option"
                        data-open-correction-scan=""
                        onClick={() => {
                          setMoreMenuOpen(false);
                          setCorrectionScanOpen(true);
                        }}
                      >
                        <span>更正影响扫描</span>
                      </button>
                      <button
                        type="button"
                        role="menuitem"
                        className="rwb-rep-filter-option"
                        data-refresh-report-workspace=""
                        onClick={() => {
                          setMoreMenuOpen(false);
                          setDeskRefreshTick((t) => t + 1);
                          props.onRefresh?.();
                        }}
                      >
                        <span>刷新列表</span>
                      </button>
                    </div>
                  ) : null}
                </div>
              ) : null}
            </div>
          ) : null}

          {props.allowed ? (
            <Button
              size="sm"
              variant="primary"
              data-report-nav-create=""
              data-report-unified-create=""
              data-create-report-workflow=""
              onClick={handleOpenCreate}
            >
              <ShellIcon name="plus" />
              <span>新建</span>
            </Button>
          ) : null}
        </div>
      </header>

      <div className="rwb-rep-page-body">
        {logicDraftBanner}
        {mainContent}
      </div>

      <GlassModal
        title={logicDraft ? logicDraft.title : '逻辑草稿预览'}
        open={Boolean(logicDraft && logicDraftPreviewOpen)}
        drawer
        size="lg"
        onClose={() => setLogicDraftPreviewOpen(false)}
        footer={
          logicDraft ? (
            <div className="rwb-action-row">
              {props.allowed ? (
                <Button
                  size="sm"
                  variant="primary"
                  onClick={() => {
                    setLogicDraftPreviewOpen(false);
                    setHandoffInboxOpen(true);
                  }}
                >
                  <ShellIcon name="document" />
                  <span>正式落稿</span>
                </Button>
              ) : null}
              <Button
                size="sm"
                variant={props.allowed ? 'secondary' : 'primary'}
                onClick={() =>
                  void copyText(
                    logicDraft.markdown || logicDraft.content || logicDraft.title,
                    '逻辑草稿全文',
                  )
                }
              >
                <ShellIcon name="copy" />
                <span>复制草稿全文</span>
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setLogicDraftPreviewOpen(false)}>
                关闭
              </Button>
            </div>
          ) : null
        }
      >
        {logicDraft ? (
          <div className="rwb-rep-tpl-markdown" data-logic-draft-preview="">
            <SafeMarkdown content={logicDraft.markdown || logicDraft.content || logicDraft.title} />
          </div>
        ) : null}
      </GlassModal>

      {props.allowed && (
        <ReportHandoffInboxModal
          open={handoffInboxOpen}
          base={base}
          incomingDraft={logicDraft}
          workflowId={detail?.id || effectiveProjectId || null}
          onClose={() => setHandoffInboxOpen(false)}
          onDismissIncoming={dismissLogicDraft}
          onFallbackCreate={(preset) => {
            setHandoffInboxOpen(false);
            setTemplateCreatePreset(preset);
          }}
          onCreated={(created) => {
            setHandoffInboxOpen(false);
            dismissLogicDraft();
            props.onRefresh?.();
            window.location.hash = created.editorUrl;
          }}
        />
      )}

      {props.allowed && (
        <ReportCreateModal
          open={createOpen || Boolean(templateCreatePreset)}
          base={base}
          projects={allItems}
          runs={[]}
          preset={templateCreatePreset || undefined}
          onClose={() => {
            setCreateOpen(false);
            setTemplateCreatePreset(null);
          }}
          onQuickCreateSeries={handleQuickCreateSeries}
          onCreated={(created: Period) => {
            setCreateOpen(false);
            setTemplateCreatePreset(null);
            props.onRefresh?.();
            const params = new URLSearchParams({ run: created.id, tab: 'production', view: 'edit' });
            window.location.hash = `#/reports/${encodeURIComponent(created.workflow)}?${params.toString()}`;
          }}
        />
      )}

      {props.allowed && (
        <ReportCorrectionCenterModal
          open={correctionScanOpen}
          api={`${base}/api/research`}
          onClose={() => setCorrectionScanOpen(false)}
          onApplied={() => {
            setDeskRefreshTick((t) => t + 1);
            props.onRefresh?.();
          }}
          onDerivedRevision={(newRunId, workflowId) => {
            setCorrectionScanOpen(false);
            props.onRefresh?.();
            const params = new URLSearchParams({ run: newRunId, tab: 'production', view: 'edit' });
            window.location.hash = `#/reports/${encodeURIComponent(workflowId)}?${params.toString()}`;
          }}
          onJumpToDelivery={(runId, workflowId) => {
            setCorrectionScanOpen(false);
            const params = new URLSearchParams({ run: runId, tab: 'production', view: 'edit' });
            window.location.hash = `#/reports/${encodeURIComponent(workflowId)}?${params.toString()}`;
          }}
        />
      )}

      {sharedModals}
    </section>
  );
}
