import { useCallback, useEffect, useState } from 'react';
import './styles/reports.css';
import { ReportDesk } from './ReportDesk';
import { ReportCreateModal, type ReportCreatePreset } from './ReportCreateModal';
import { ReportNavShell, type ReportNavKey } from './ReportNavShell';
import { ReportTemplateLibrary } from './ReportTemplateLibrary';
import { ReportStyleRulesPanel } from './ReportStyleRulesPanel';
import type { Period } from './report-editor-api';
import {
  Button,
  GlassModal,
  RefreshButton,
  StateView,
  StatusBanner,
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
  readLogicDraftHandoff,
  readReportsBasePath,
  reportHref,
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

export interface ReportsWorkspaceComponentProps extends ReportsWorkspaceProps {
  onReportAction?: (action: string, payload?: Record<string, unknown>) => void;
}

export function ReportsWorkspace(props: ReportsWorkspaceComponentProps) {
  const currentAccount = (
    globalThis as {
      __RWB_ACCOUNT__?: { id?: string; username?: string; role?: string; primary?: boolean };
    }
  ).__RWB_ACCOUNT__;
  const isAdmin = currentAccount?.role === 'admin';
  const topView = props.reportView || (props.projectId ? 'workflows' : 'desk');
  const library = ['library', 'local', 'team'].includes(topView);
  const subView = topView === 'library' && !props.allowed ? 'local' : topView;
  const base = readReportsBasePath();

  const navigateView = (view: string) => {
    window.location.hash = view === 'desk' ? '#/reports' : `#/reports?view=${view}`;
  };

  const [dispatchOpen, setDispatchOpen] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<ReportProjectSummary | null>(null);
  const [mcpGuideOpen, setMcpGuideOpen] = useState(false);
  const [templateCreatePreset, setTemplateCreatePreset] = useState<ReportCreatePreset | null>(null);
  const [templateSubTab, setTemplateSubTab] = useState<'smart' | 'rules' | 'team'>('smart');
  const [deskMode, setDeskMode] = useState<'all' | 'todo'>('all');
  const [deskCounts, setDeskCounts] = useState<{ all?: number; todo?: number }>({});
  const handleCountsChange = useCallback((next: { all: number; todo: number }) => {
    setDeskCounts((prev) =>
      prev.all === next.all && prev.todo === next.todo ? prev : next,
    );
  }, []);
  const [navCreateOpen, setNavCreateOpen] = useState(false);
  const [deskCreateTick, setDeskCreateTick] = useState(0);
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
  const activeId = props.projectId || detail?.id || allItems[0]?.id || '';
  const tab = props.activeTab;

  // Full-viewport immersive Document Studio (no outer nav tree; ReportEditor owns left outline + canvas + AI companion)
  if (props.reportEditor && props.allowed) {
    return (
      <section
        className="report-workspace rwb-reports-workspace rwb-rep-editor-root"
        data-rwb-react-reports="true"
        data-report-workspace=""
        aria-label="研报文档工作室"
      >
        {props.error && <StatusBanner tone="danger">{props.error}</StatusBanner>}
        <ReportDesk
          projects={allItems}
          editorId={props.selectedRunId}
          projectId={props.projectId}
          base={base}
          refresh={props.onRefresh}
        />
      </section>
    );
  }

  const activeNavKey: ReportNavKey =
    topView === 'desk'
      ? deskMode === 'todo'
        ? 'todo'
        : 'all'
      : subView === 'local'
        ? 'local'
        : topView === 'team'
          ? 'team'
          : library
            ? 'knowledge'
            : topView === 'templates'
              ? templateSubTab === 'rules'
                ? 'templates_rules'
                : templateSubTab === 'team' || !props.allowed
                  ? 'templates_team'
                  : 'templates_smart'
              : activeId
                ? `series:${activeId}`
                : 'all';

  const handleSelectNav = (key: ReportNavKey) => {
    if (key === 'all') {
      setDeskMode('all');
      navigateView('desk');
      return;
    }
    if (key === 'todo') {
      setDeskMode('todo');
      navigateView('desk');
      return;
    }
    if (key === 'knowledge') {
      navigateView('library');
      return;
    }
    if (key === 'local') {
      navigateView('local');
      return;
    }
    if (key === 'team') {
      navigateView('team');
      return;
    }
    if (key === 'templates_smart') {
      setTemplateSubTab('smart');
      navigateView('templates');
      return;
    }
    if (key === 'templates_rules') {
      setTemplateSubTab('rules');
      navigateView('templates');
      return;
    }
    if (key === 'templates_team') {
      setTemplateSubTab('team');
      navigateView('templates');
      return;
    }
    if (key.startsWith('series:')) {
      const id = key.slice('series:'.length);
      if (props.onSelectProject) {
        props.onSelectProject(id);
      } else if (typeof window !== 'undefined') {
        window.location.hash = reportHref(id, 'production');
      }
    }
  };

  const handleOpenCreate = () => {
    if (topView === 'desk' || subView === 'library') {
      setDeskCreateTick((n) => n + 1);
    } else {
      setNavCreateOpen(true);
    }
  };

  const handleQuickCreateSeries = props.onQuickCreate
    ? async (name: string) => {
        const id = slugifyId(name) || `report-${Date.now().toString(36)}`;
        await props.onQuickCreate?.({ workflow_id: id, name });
      }
    : undefined;

  const copyWorkflowBrief = async () => {
    if (!detail) return;
    const brief = await props.onFetchBrief?.(detail.id, props.selectedRunId);
    if (brief?.clipboard_prompt) {
      await copyText(brief.clipboard_prompt, '报告生产任务包');
    }
  };

  const noticeNodes = (
    <>
      {(props.notices || []).map((n, idx) => (
        <StatusBanner key={n.id || `rep-notice-${idx}`} tone={toTone(n.tone)}>
          {n.text}
        </StatusBanner>
      ))}
      {props.error ? (
        <StatusBanner
          tone="danger"
          actions={
            <Button size="sm" data-refresh-report-workspace="" onClick={props.onRefresh}>
              重试
            </Button>
          }
        >
          {props.error}
        </StatusBanner>
      ) : null}
    </>
  );

  let mainContent: React.ReactNode;

  if (topView === 'desk' || subView === 'library') {
    mainContent = props.allowed ? (
      <>
        {props.error && <StatusBanner tone="danger">{props.error}</StatusBanner>}
        <ReportDesk
          projects={allItems}
          library={library}
          todoOnly={!library && deskMode === 'todo'}
          projectId={props.projectId}
          base={base}
          refresh={props.onRefresh}
          externalCreateTrigger={deskCreateTick}
          onCountsChange={handleCountsChange}
        />
      </>
    ) : (
      <LocalReportsSection onPublishedToTeam={() => navigateView('team')} />
    );
  } else if (subView === 'local') {
    mainContent = (
      <div className="rwb-rd-shell rwb-stack-md">
        <LocalReportsSection onPublishedToTeam={() => navigateView('team')} />
      </div>
    );
  } else if (topView === 'team') {
    mainContent = (
      <div className="rwb-rd-shell rwb-stack-md">
        <TeamReportsSection
          isAdmin={isAdmin}
          currentUserId={currentAccount?.id}
          currentUsername={currentAccount?.username}
        />
      </div>
    );
  } else if (topView === 'templates') {
    const activeTplTab = props.allowed ? templateSubTab : 'team';
    mainContent =
      activeTplTab === 'smart' && props.allowed ? (
        <ReportTemplateLibrary
          base={base}
          projects={allItems}
          onCreatedDraft={(created: Period) => {
            props.onRefresh?.();
            const params = new URLSearchParams({ run: created.id, tab: 'production', view: 'edit' });
            window.location.hash = `#/reports/${encodeURIComponent(created.workflow)}?${params.toString()}`;
          }}
        />
      ) : activeTplTab === 'rules' && props.allowed ? (
        <div className="rwb-rd-shell rwb-stack-md" aria-label="风格与长期规则">
          <header className="rwb-rd-page-head">
            <div className="rwb-rd-page-title">
              <h1>风格与长期规则</h1>
            </div>
          </header>
          <ReportStyleRulesPanel base={base} />
        </div>
      ) : (
        <div className="rwb-rd-shell rwb-stack-md" aria-label="智能模板库 · 团队只读模板">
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
      );
  } else if (!props.allowed) {
    mainContent = (
      <div className="rwb-sticky-page-head">
        <StateView variant="empty" title="暂无报告工作流管理权限">
          <p>当前账户没有固定报告工作流权限。</p>
        </StateView>
      </div>
    );
  } else if (props.invalid) {
    mainContent = (
      <div className="rwb-sticky-page-head">
        <StateView
          variant="empty"
          title="报告地址无效"
          action={
            <Button size="sm" variant="secondary" onClick={() => handleSelectNav('all')}>
              返回全部报告
            </Button>
          }
        >
          <p>请从左侧导航重新选择报告或定期系列。</p>
        </StateView>
      </div>
    );
  } else if (Boolean(props.projectId && (!detail || detail.id !== props.projectId)) && !props.loading) {
    mainContent = (
      <div className="rwb-sticky-page-head rwb-stack-sm">
        {noticeNodes}
        <StateView
          variant="empty"
          title="报告项目不存在或不可访问"
          action={
            <Button size="sm" variant="secondary" onClick={() => handleSelectNav('all')}>
              返回全部报告
            </Button>
          }
        />
      </div>
    );
  } else if (!allItems.length && !props.loading && !detail) {
    mainContent = (
      <div className="rwb-stack-sm">
        {noticeNodes}
        <StateView
          variant="empty"
          title="尚无定期报告系列"
          action={
            <Button variant="primary" size="sm" onClick={() => setNavCreateOpen(true)}>
              新建报告
            </Button>
          }
        >
          <p>点击左侧「定期系列 +」创建定期报告，或直接新建一份专题研报。</p>
        </StateView>
      </div>
    );
  } else if (!detail) {
    mainContent = <StateView variant="loading" layout="detail" title="正在读取定期系列…" />;
  } else {
    const activeSummary = allItems.find((it) => it.id === detail.id) || null;
    mainContent = (
      <div className="rwb-rd-shell rwb-stack-md">
        {noticeNodes}
        <header className="rwb-sticky-page-head rwb-rd-series-head">
          <div className="rwb-rd-series-top">
            <div className="rwb-rd-page-title">
              <h1>{detail.name}</h1>
              {detail.currentVersion ? (
                <span className="rwb-rd-page-count rwb-mono-num">v{detail.currentVersion}</span>
              ) : null}
            </div>
            <div className="rwb-action-row">
              <Button size="sm" variant="ghost" onClick={() => setMcpGuideOpen(true)}>
                <ShellIcon name="terminal" />
                <span>MCP 接入</span>
              </Button>
              <Button size="sm" variant="ghost" disabled={props.busy} onClick={() => void copyWorkflowBrief()}>
                <ShellIcon name="copy" />
                <span>复制任务包</span>
              </Button>
              <RefreshButton
                size="sm"
                iconOnly
                label="刷新状态"
                loading={Boolean(props.loading)}
                disabled={props.busy || props.loading}
                data-refresh-report-workspace=""
                onClick={props.onRefresh}
              />
              {activeSummary && props.onDeleteWorkflow && (
                <Button
                  size="sm"
                  variant="ghost"
                  aria-label="删除系列"
                  data-tooltip="删除该定期系列"
                  disabled={props.busy}
                  onClick={() => setDeleteTarget(activeSummary)}
                >
                  <ShellIcon name="trash" />
                </Button>
              )}
              <Button
                size="sm"
                variant={
                  tab === 'production' &&
                  (detail.runs.find((r) => r.id === props.selectedRunId) || detail.runs[0])
                    ?.status === 'awaiting_review'
                    ? 'secondary'
                    : 'primary'
                }
                data-report-trigger=""
                disabled={props.busy || props.loading || !detail.ready}
                onClick={() => setDispatchOpen(true)}
              >
                <span>派发本期</span>
              </Button>
            </div>
          </div>

          <nav className="rwb-rep-detail-tabs" role="tablist" aria-label="报告栏目">
            {(
              [
                ['production', '本期与审阅'],
                ['configuration', '规范与步骤'],
                ['history', '历史归档'],
              ] as const
            ).map(([key, label]) => {
              const active = tab === key;
              return (
                <a
                  key={key}
                  role="tab"
                  aria-selected={active}
                  aria-current={active ? 'page' : undefined}
                  href={sanitizeHref(reportHref(detail.id, key, props.selectedRunId))}
                  className={`rwb-rep-detail-tab${active ? ' is-active' : ''}`}
                  onClick={(e) => {
                    if (props.onTabChange) {
                      e.preventDefault();
                      props.onTabChange(key);
                    }
                  }}
                >
                  <span>{label}</span>
                  {key === 'history' && detail.runs.length ? (
                    <span className="rwb-rep-tab-count rwb-mono-num">{detail.runs.length}</span>
                  ) : null}
                </a>
              );
            })}
          </nav>
        </header>

        {tab === 'production' ? (
          <ReportSeriesView
            detail={detail}
            selectedRunId={props.selectedRunId}
            busy={props.busy}
            onSelectRun={props.onSelectRun}
            onCancelRun={props.onCancelRun}
            onUploadArtifact={props.onUploadArtifact}
            onReviewRun={props.onReviewRun}
            onFetchBrief={props.onFetchBrief}
            onOpenDispatch={() => setDispatchOpen(true)}
          />
        ) : tab === 'configuration' ? (
          <ReportSeriesSettingsDrawer
            detail={detail}
            busy={props.busy}
            onSaveSchedule={props.onSaveSchedule}
            onSaveSpec={props.onSaveSpec}
            onUploadTemplate={props.onUploadTemplate}
          />
        ) : (
          <ReportSeriesHistoryView
            detail={detail}
            busy={props.busy}
            onSelectRun={props.onSelectRun}
            onCancelRun={props.onCancelRun}
          />
        )}
      </div>
    );
  }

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

  return (
    <section
      className="report-workspace rwb-reports-workspace rwb-rep-nav-root"
      data-rwb-react-reports="true"
      data-report-workspace=""
      aria-label="研报工作空间"
    >
      <ReportNavShell
        activeKey={activeNavKey}
        projects={allItems}
        allCount={deskCounts.all}
        todoCount={deskCounts.todo}
        allowed={props.allowed}
        base={base}
        onSelectNav={handleSelectNav}
        onOpenCreate={handleOpenCreate}
        onQuickCreateSeries={handleQuickCreateSeries}
      >
        {logicDraftBanner}
        {mainContent}
      </ReportNavShell>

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
          workflowId={detail?.id || props.projectId || null}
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
          open={navCreateOpen || Boolean(templateCreatePreset)}
          base={base}
          projects={allItems}
          runs={[]}
          preset={templateCreatePreset || undefined}
          onClose={() => {
            setNavCreateOpen(false);
            setTemplateCreatePreset(null);
          }}
          onCreated={(created: Period) => {
            setNavCreateOpen(false);
            setTemplateCreatePreset(null);
            props.onRefresh?.();
            const params = new URLSearchParams({ run: created.id, tab: 'production', view: 'edit' });
            window.location.hash = `#/reports/${encodeURIComponent(created.workflow)}?${params.toString()}`;
          }}
        />
      )}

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
                if (res) setDeleteTarget(null);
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
    </section>
  );
}
