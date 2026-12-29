import { ResearchDrafts } from './ResearchDrafts';
import { useCallback, useEffect, useState } from 'react';
import './styles/reports.css';
import { ReportDesk, type ReportDeskStatusFilter } from './ReportDesk';
import { ReportCreateModal, type ReportCreatePreset } from './ReportCreateModal';
import { ReportTemplateLibrary } from './ReportTemplateLibrary';
import { ReportStyleRulesPanel } from './ReportStyleRulesPanel';
import type { Period } from './report-editor-api';
import {
  Button,
  GlassModal,
  RefreshButton,
  SegmentedControl,
  StateView,
  StatusBanner,
  Tabs,
  TightSelect,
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
type TemplateRuleFilter = 'smart' | 'team' | 'rules';
type GovernanceDrawerTab = 'production' | 'configuration' | 'governance';

const LEGACY_REPORT_PROJECT_VIEWS = new Set([
  'desk',
  'workflows',
  'library',
  'templates',
  'local',
  'team',
]);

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

  const [statusFilter, setStatusFilter] = useState<ReportDeskStatusFilter>(() =>
    topView === 'workflows' && !effectiveProjectId ? 'series' : 'all',
  );
  const [searchQuery, setSearchQuery] = useState('');
  const [deskRefreshTick, setDeskRefreshTick] = useState(0);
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
    series: number;
    finalized: number;
  }>({ all: 0, todo: 0, series: 0, finalized: 0 });
  const handleCountsChange = useCallback(
    (next: { all: number; todo: number; series: number; finalized: number }) => {
      setDeskCounts((prev) =>
        prev.all === next.all &&
        prev.todo === next.todo &&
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
  const [templateFilter, setTemplateFilter] = useState<TemplateRuleFilter>('smart');

  // Sync route changes to clean sub-states
  useEffect(() => {
    if (topView === 'templates') setAssetsSubTab('templates_rules');
    else if (topView === 'library' && props.allowed) setAssetsSubTab('viewpoints');
    else if (topView === 'workflows' && !effectiveProjectId) setStatusFilter('series');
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
        <ReportDesk
          projects={allItems}
          library
          hideHeader
          base={base}
          refresh={props.onRefresh}
        />
      );
    } else {
      const effectiveTplFilter: TemplateRuleFilter = props.allowed ? templateFilter : 'team';
      mainContent = (
        <div className="rwb-rd-shell rwb-stack-md" aria-label="模板与规则">
          {props.allowed ? (
            <div className="rwb-rep-assets-bar">
              <SegmentedControl
                label="模板与规则分类"
                hideLegend
                size="sm"
                value={effectiveTplFilter}
                onChange={(val) => setTemplateFilter(val as TemplateRuleFilter)}
                options={[
                  { value: 'smart', label: '智能模板' },
                  { value: 'team', label: '团队模板' },
                  { value: 'rules', label: '写作规则' },
                ]}
              />
            </div>
          ) : null}

          {effectiveTplFilter === 'smart' && props.allowed ? (
            <ReportTemplateLibrary
              base={base}
              projects={allItems}
              onCreatedDraft={(created: Period) => {
                props.onRefresh?.();
                const params = new URLSearchParams({ run: created.id, tab: 'production', view: 'edit' });
                window.location.hash = `#/reports/${encodeURIComponent(created.workflow)}?${params.toString()}`;
              }}
            />
          ) : effectiveTplFilter === 'rules' && props.allowed ? (
            <div className="rwb-stack-md" aria-label="风格与长期规则">
              <ReportStyleRulesPanel base={base} />
            </div>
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
      {/* Single edge-to-edge top bar (Zero 220px left tree — aligned with Market & Intel) */}
      <header
        className="rwb-rep-top-bar rwb-sticky-page-head"
        data-report-top-bar=""
        data-report-nav-shell=""
        aria-label="报告顶栏"
      >
        <div className="rwb-rep-top-left">
          <Tabs
            label="报告视图"
            gliding
            value={topSection}
            onChange={(next) => {
              if (next === 'assets') {
                setAssetsSubTab('templates_rules');
                navigateView('templates');
              } else {
                navigateView('desk');
              }
            }}
            items={[
              { value: 'reports', label: '报告' },
              { value: 'assets', label: '模板与复盘' },
            ]}
          />

          <span className="rwb-rep-top-sep" aria-hidden="true" />

          {topSection === 'reports' ? (
            <>
              {reportSource === 'mine' && props.allowed ? (
                <SegmentedControl
                  label="报告状态筛选"
                  hideLegend
                  size="sm"
                  value={statusFilter}
                  onChange={(val) => setStatusFilter(val as ReportDeskStatusFilter)}
                  options={[
                    { value: 'all', label: '全部' },
                    {
                      value: 'todo',
                      label: deskCounts.todo > 0 ? `待处理 ${deskCounts.todo}` : '待处理',
                    },
                    { value: 'series', label: '定期' },
                    { value: 'finalized', label: '已定稿' },
                  ]}
                />
              ) : null}

              <div className="rwb-rep-source-select" data-report-source-select="">
                <TightSelect
                  name="report_source"
                  label="报告来源"
                  value={reportSource}
                  options={
                    props.allowed
                      ? [
                          ['mine', '我的'],
                          ['team', '团队'],
                          ['local', '本机'],
                        ]
                      : [
                          ['local', '本机'],
                          ['team', '团队'],
                        ]
                  }
                  onChange={(next) => {
                    if (next === 'team') navigateView('team');
                    else if (next === 'local') navigateView('local');
                    else navigateView('desk');
                  }}
                />
              </div>
            </>
          ) : (
            <SegmentedControl
              label="模板与复盘栏目"
              hideLegend
              size="sm"
              value={assetsSubTab}
              onChange={(val) => {
                const next = val as AssetsSubTab;
                setAssetsSubTab(next);
                navigateView(next === 'viewpoints' ? 'library' : 'templates');
              }}
              options={[
                { value: 'templates_rules', label: '模板与规则' },
                ...(props.allowed ? [{ value: 'viewpoints', label: '观点复盘' }] : []),
              ]}
            />
          )}
        </div>

        <div className="rwb-rep-top-right">
          {topSection === 'reports' &&
          reportSource === 'mine' &&
          props.allowed &&
          (statusFilter === 'todo' || deskCounts.todo > 0) ? (
            <Button
              size="sm"
              variant="secondary"
              data-open-correction-scan=""
              onClick={() => setCorrectionScanOpen(true)}
            >
              更正影响扫描
            </Button>
          ) : null}

          {topSection === 'reports' && reportSource === 'mine' && props.allowed ? (
            <input
              type="search"
              className="rwb-rd-search-input rwb-rep-top-search"
              aria-label="搜索报告和期次"
              placeholder="搜索报告或期次..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
            />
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
              <span>新建报告</span>
            </Button>
          ) : null}

          {topSection === 'reports' && reportSource === 'mine' && props.allowed ? (
            <RefreshButton
              iconOnly
              size="sm"
              loading={Boolean(props.loading)}
              onClick={() => {
                setDeskRefreshTick((t) => t + 1);
                props.onRefresh?.();
              }}
            />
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
