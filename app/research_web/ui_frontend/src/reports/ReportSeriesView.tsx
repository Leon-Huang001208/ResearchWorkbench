import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Badge,
  Button,
  GlassModal,
  SegmentedControl,
  Select,
  StateView,
  StatusBanner,
  ToggleSwitch,
  notifyToast,
} from '../components';
import { ShellIcon } from '../icons';
import {
  fetchRefreshStatus,
  triggerPeriodicRefresh,
  type PeriodicRefreshStatusResponse,
  type TriggerPeriodicRefreshResponse,
} from '../report-editor-api';
import { sanitizeHref } from '../workspace-utils';
import type {
  ReportProjectDetailModel,
  ReportRunDetailModel,
  ReportRunStepStateModel,
  ReportsWorkspaceProps,
} from '../workspace-types';
import {
  RunCollaborationSection,
  WorkflowOrchestrationSection,
} from '../ReportOrchestrationPanel';
import {
  RunProductionControlSection,
  WorkflowProductionControlSection,
} from '../ReportProductionControlPanel';
import {
  RunQualityReviewSection,
  WorkflowQualityPolicySection,
} from '../ReportQualityReviewPanel';
import {
  RunAccessCollabSection,
  WorkflowAccessPolicySection,
} from '../ReportAccessCollabPanel';
import {
  RunKnowledgeIngestSection,
  WorkflowKnowledgePolicySection,
} from '../ReportKnowledgeInsightsPanel';
import {
  RunDeliveryExecutionSection,
  WorkflowDeliveryPlansSection,
} from '../ReportDeliveryPlanPanel';
import {
  STEP_STATUS_LABELS,
  copyText,
  formatShortRunId,
  readReportsBasePath,
  reportHref,
  runStatusTone,
  stepStatusDotTone,
} from './report-workspace-helpers';
import {
  StudioStageProgressBar,
  type StudioStageId,
  type WindWorkbookBlockerInfo,
} from './editor/StudioStageProgressBar';
import { FinalizeDeliveryDrawer } from './editor/FinalizeDeliveryDrawer';
import { ReportCorrectionCenterModal } from './ReportCorrectionCenterModal';
import '../styles/report-r4-flow.css';

interface R4PeriodicRefreshStatus extends PeriodicRefreshStatusResponse {
  workbook_blocker?: WindWorkbookBlockerInfo;
  scheduled_auto_draft?: {
    enabled: boolean;
    default_enabled: boolean;
    mode: string;
    summary: string;
  };
}

const DEPENDENCY_STATUS_LABELS: Record<string, { label: string; tone: 'success' | 'warning' | 'neutral' }> = {
  ready: { label: '触发就绪', tone: 'success' },
  waiting: { label: '等待信号', tone: 'neutral' },
  blocked_correction_window: { label: '更正窗口暂停', tone: 'warning' },
};

function PeriodicRefreshCard({
  runId,
  canUpload,
  isFinalized,
  onTriggerUpload,
  onRefreshComplete,
}: {
  runId: string;
  canUpload: boolean;
  isFinalized: boolean;
  onTriggerUpload: () => void;
  onRefreshComplete?: () => void;
}) {
  const api = `${readReportsBasePath()}/api/research`;
  const [status, setStatus] = useState<PeriodicRefreshStatusResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshingRoute, setRefreshingRoute] = useState<string | null>(null);
  const [lastResult, setLastResult] = useState<TriggerPeriodicRefreshResponse | null>(null);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    if (!runId) return;
    setLoading(true);
    setError('');
    try {
      const resp = await fetchRefreshStatus(api, runId);
      setStatus(resp);
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载数据刷新状态失败');
    } finally {
      setLoading(false);
    }
  }, [api, runId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function handleTriggerRoute(routeId: 'datahub_pit' | 'excel_upload' | 'wind_excel') {
    if (routeId === 'excel_upload' && canUpload) {
      onTriggerUpload();
      return;
    }
    setRefreshingRoute(routeId);
    setError('');
    try {
      const resp = await triggerPeriodicRefresh(api, runId, { route: routeId });
      setLastResult(resp);
      notifyToast(
        resp.route === 'datahub_pit'
          ? `已拉取 ${resp.metrics_count} 项 DataHub/PIT 指标快照`
          : resp.smart_update_hint || '已完成数据刷新检查',
        { tone: resp.degraded ? 'info' : 'success' },
      );
      await load();
      onRefreshComplete?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : '执行数据刷新失败');
    } finally {
      setRefreshingRoute(null);
    }
  }

  const auto = status?.automation_summary;
  const depMeta =
    (auto && DEPENDENCY_STATUS_LABELS[auto.dependency_status]) || DEPENDENCY_STATUS_LABELS.ready;
  const latestSnap = lastResult
    ? {
        sha: lastResult.snapshot_sha256,
        count: lastResult.metrics_count,
        at: lastResult.refreshed_at,
      }
    : status?.last_refresh
      ? {
          sha: status.last_refresh.snapshot_sha256,
          count: status.last_refresh.metrics_count,
          at: status.last_refresh.refreshed_at,
        }
      : null;

  return (
    <section className="rwb-refresh-card" data-report-refresh-panel="" aria-label="数据与底稿刷新">
      <header className="rwb-rep-pane-head">
        <h3>数据与底稿刷新</h3>
        {latestSnap ? (
          <span className="rwb-muted-sm rwb-mono-num">
            快照 {String(latestSnap.sha || '').slice(0, 12)} · {latestSnap.count} 项指标
            {latestSnap.at ? ` · ${new Date(latestSnap.at * 1000).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })}` : ''}
          </span>
        ) : loading ? (
          <span className="rwb-muted-sm">检测中…</span>
        ) : null}
      </header>

      {error ? <StatusBanner tone="danger">{error}</StatusBanner> : null}

      {status?.routes?.length ? (
        <div className="rwb-refresh-routes">
          {status.routes.map((route) => {
            const isWindUnavailable = route.id === 'wind_excel' && !route.available;
            const isDatahub = route.id === 'datahub_pit';
            const isExcel = route.id === 'excel_upload';
            return (
              <div
                key={route.id}
                className="rwb-refresh-row"
                data-refresh-route={route.id}
              >
                <div className="rwb-refresh-row-main">
                  <div className="rwb-refresh-row-head">
                    <strong>{route.label}</strong>
                    {isWindUnavailable ? (
                      <Badge size="sm" tone="neutral">
                        需 Windows 真机
                      </Badge>
                    ) : route.status === 'degraded' ? (
                      <Badge size="sm" tone="warning">
                        缓存模式
                      </Badge>
                    ) : (
                      <Badge size="sm" tone="success">
                        {isDatahub ? 'Mac 原生就绪' : '可用'}
                      </Badge>
                    )}
                  </div>
                  <span className="rwb-refresh-row-meta">
                    {route.reason}
                    {isExcel && route.attached_workbooks?.length
                      ? ` · 已挂接 ${route.attached_workbooks.length} 份底稿`
                      : ''}
                    {isDatahub && route.last_snapshot_sha256
                      ? ` · SHA ${route.last_snapshot_sha256.slice(0, 10)}`
                      : ''}
                  </span>
                </div>

                {isWindUnavailable ? (
                  <Button size="sm" variant="ghost" disabled>
                    宿主不支持
                  </Button>
                ) : (
                  <Button
                    size="sm"
                    variant={isDatahub ? 'primary' : 'secondary'}
                    disabled={isFinalized || Boolean(refreshingRoute)}
                    pending={refreshingRoute === route.id}
                    data-trigger-refresh-route={route.id}
                    onClick={() => void handleTriggerRoute(route.id)}
                  >
                    {isDatahub ? '立即刷新' : isExcel ? '上传 / 智能更新' : '执行回放'}
                  </Button>
                )}
              </div>
            );
          })}
        </div>
      ) : !loading ? (
        <p className="rwb-muted-sm">暂未获取到刷新路线状态。</p>
      ) : null}

      {auto ? (
        <div className="rwb-refresh-auto-bar" data-refresh-automation-summary="">
          <span>
            触发条件：{auto.trigger_labels?.length ? auto.trigger_labels.join(' · ') : '手动触发'}
            {auto.pending_signals_count ? ` · 待处理信号 ${auto.pending_signals_count}` : ''}
          </span>
          <Badge size="sm" tone={depMeta.tone}>
            {auto.correction_window_active && auto.correction_window_reason
              ? `${depMeta.label} · ${auto.correction_window_reason}`
              : depMeta.label}
          </Badge>
        </div>
      ) : null}
    </section>
  );
}

interface RunCorrectionMarker {
  kind: 'invalidated' | 'correction_review';
  label: string;
  tone: 'danger' | 'warning';
}

function resolveRunCorrectionMarker(run: ReportRunDetailModel): RunCorrectionMarker | null {
  const status = String(run.status || '').toLowerCase();
  const missing = run.missing || [];
  if (
    run.finalizationStatus === 'invalidated' ||
    run.invalid ||
    missing.some((m) => /citation_invalid|invalidated|reference_invalid/i.test(String(m)))
  ) {
    return { kind: 'invalidated', label: '引用失效', tone: 'danger' };
  }
  if (
    status === 'correction_review' ||
    status === 'whole_report_review_required' ||
    status === 'correction_pending' ||
    missing.some((m) => /correction|whole_report_review/i.test(String(m))) ||
    /更正待复核|整篇待复核/.test(run.revisionNotes || run.reviewNotes || '')
  ) {
    return { kind: 'correction_review', label: '更正待复核', tone: 'warning' };
  }
  return null;
}

function RejectReviewModal({
  open,
  busy,
  onClose,
  onConfirm,
}: {
  open: boolean;
  busy?: boolean;
  onClose: () => void;
  onConfirm: (notes: string, redispatch: boolean) => Promise<unknown> | void;
}) {
  const [notes, setNotes] = useState('');
  const [redispatch, setRedispatch] = useState(true);

  useEffect(() => {
    if (open) {
      setNotes('');
      setRedispatch(true);
    }
  }, [open]);

  return (
    <GlassModal
      open={open}
      onClose={onClose}
      title="退回修订"
      size="md"
      footer={
        <div className="rwb-action-row">
          <Button variant="secondary" size="sm" onClick={onClose} disabled={busy}>
            取消
          </Button>
          <Button
            variant="primary"
            size="sm"
            pending={busy}
            onClick={async () => {
              const res = await onConfirm(notes.trim(), redispatch);
              if (res) onClose();
            }}
          >
            {redispatch ? '退回并重派 Harness' : '退回'}
          </Button>
        </div>
      }
    >
      <div className="rwb-stack-md">
        <label className="rwb-field">
          <span>修订批注（将直接附在下一轮任务包顶部）</span>
          <textarea
            className="rwb-textarea"
            rows={4}
            placeholder="写明需要补齐的数据口径、修改的段落或重新生成的格式"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
          />
        </label>
        <ToggleSwitch
          label="自动创建带批注的新派发单，供外部 Agent 通过 MCP 立即接手"
          checked={redispatch}
          onChange={(e) => setRedispatch(e.target.checked)}
        />
      </div>
    </GlassModal>
  );
}

function ExecutionBlueprintSection({
  detail,
  run,
}: {
  detail: ReportProjectDetailModel;
  run: ReportRunDetailModel | null;
}) {
  const [view, setView] = useState<'steps' | 'content'>('steps');
  const [expandedStepIds, setExpandedStepIds] = useState<Record<string, boolean>>({});

  const steps: ReportRunStepStateModel[] = useMemo(() => {
    if (run?.stepStates?.length) return run.stepStates;
    const inferredStatus: ReportRunStepStateModel['status'] =
      run?.finalizationStatus === 'finalized' || run?.status === 'completed'
        ? 'completed'
        : 'pending';
    return (detail.workflowSteps || []).map((step) => ({
      ...step,
      status: inferredStatus,
      note: '',
    }));
  }, [run?.stepStates, run?.status, run?.finalizationStatus, detail.workflowSteps]);

  const blueprint = detail.contentBlueprint;
  const workbooks = detail.workbookPolicies || [];
  const charts = blueprint?.charts || [];
  const tables = blueprint?.tables || [];
  const narratives = blueprint?.narratives || [];
  const fields = blueprint?.fields || [];
  const totalContentCount = workbooks.length + charts.length + tables.length + narratives.length + fields.length;

  const allChannels = useMemo(() => {
    const seen: string[] = [];
    for (const step of steps) {
      for (const ch of step.channels || []) {
        if (ch && !seen.includes(ch)) seen.push(ch);
      }
    }
    return seen;
  }, [steps]);

  const completedCount = steps.filter((s) => s.status === 'completed').length;
  const runningStep = steps.find((s) => s.status === 'running');

  if (!steps.length && !totalContentCount) return null;

  const toggleExpand = (id: string) => {
    setExpandedStepIds((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  return (
    <section className="rwb-rep-pipeline" aria-label="执行步骤与更新内容清单">
      <header className="rwb-rep-pipeline-head">
        <div className="rwb-rep-pipeline-title">
          <h3>执行步骤与更新清单</h3>
          <span className="rwb-muted-sm rwb-mono-num">
            {run
              ? runningStep
                ? `进行中：${runningStep.title}（${completedCount}/${steps.length}）`
                : `已完成 ${completedCount}/${steps.length} 步`
              : `共 ${steps.length} 步`}
          </span>
          {allChannels.length ? (
            <span className="rwb-rep-pipeline-channels">
              {allChannels.slice(0, 6).join(' · ')}
            </span>
          ) : null}
        </div>

        {totalContentCount > 0 ? (
          <div className="rwb-rep-seg" role="tablist" aria-label="切换执行视图">
            <button
              type="button"
              role="tab"
              aria-selected={view === 'steps'}
              className={`rwb-rep-seg-btn${view === 'steps' ? ' is-active' : ''}`}
              onClick={() => setView('steps')}
            >
              <span>执行步骤</span>
              <span className="rwb-rep-tab-count rwb-mono-num">{steps.length}</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={view === 'content'}
              className={`rwb-rep-seg-btn${view === 'content' ? ' is-active' : ''}`}
              onClick={() => setView('content')}
            >
              <span>更新内容</span>
              <span className="rwb-rep-tab-count rwb-mono-num">{totalContentCount}</span>
            </button>
          </div>
        ) : null}
      </header>

      {view === 'steps' ? (
        <ol className="rwb-rep-step-list">
          {steps.map((step, idx) => {
            const expanded = Boolean(expandedStepIds[step.id]);
            const targets = step.targets || [];
            const visibleTargets = expanded ? targets : targets.slice(0, 5);
            const hiddenCount = Math.max(0, targets.length - visibleTargets.length);
            const stateTone = stepStatusDotTone(step.status);

            return (
              <li
                key={`${step.id}-${idx}`}
                className={`rwb-rep-step-row${step.status === 'running' ? ' is-running' : ''}`}
                data-report-step={step.id}
              >
                <div className="rwb-rep-step-idx">
                  <span className="rwb-mono-num">{String(step.order || idx + 1).padStart(2, '0')}</span>
                </div>

                <div className="rwb-rep-step-body">
                  <div className="rwb-rep-step-title-line">
                    <strong>{step.title}</strong>
                    {(step.channels || []).map((ch) => (
                      <span key={ch} className="rwb-rep-ch-chip">
                        {ch}
                      </span>
                    ))}
                  </div>
                  {step.instruction ? (
                    <p className="rwb-rep-step-desc">{step.instruction}</p>
                  ) : null}
                  {targets.length ? (
                    <div className="rwb-rep-step-targets">
                      {visibleTargets.map((target, tIdx) => (
                        <span key={`${target}-${tIdx}`} className="rwb-rep-target-token" data-tooltip={target}>
                          {target}
                        </span>
                      ))}
                      {hiddenCount > 0 ? (
                        <button
                          type="button"
                          className="rwb-rep-inline-btn rwb-rep-more-btn"
                          onClick={() => toggleExpand(step.id)}
                        >
                          +{hiddenCount} 项
                        </button>
                      ) : expanded && targets.length > 5 ? (
                        <button
                          type="button"
                          className="rwb-rep-inline-btn rwb-rep-more-btn"
                          onClick={() => toggleExpand(step.id)}
                        >
                          收起
                        </button>
                      ) : null}
                    </div>
                  ) : null}
                  {step.note ? (
                    <p className="rwb-rep-step-note">
                      <span>Agent 回执：</span>
                      <span>{step.note}</span>
                    </p>
                  ) : null}
                </div>

                <div className="rwb-rep-step-status">
                  <span className={`rwb-rep-step-state is-${stateTone}`}>
                    {STEP_STATUS_LABELS[step.status]}
                  </span>
                  {step.updatedAtLabel ? (
                    <span className="rwb-muted-sm rwb-mono-num">{step.updatedAtLabel}</span>
                  ) : null}
                </div>
              </li>
            );
          })}
        </ol>
      ) : (
        <div className="rwb-rep-content-groups">
          {workbooks.length ? (
            <div className="rwb-rep-content-group">
              <div className="rwb-rep-content-group-head">
                <h4>Excel 底稿刷新</h4>
                <span className="rwb-muted-sm rwb-mono-num">{workbooks.length} 份</span>
              </div>
              <div className="rwb-rep-content-rows">
                {workbooks.map((wb) => (
                  <div key={wb.workbook} className="rwb-rep-content-row">
                    <div className="rwb-rep-content-main">
                      <strong className="rwb-mono-sm" data-tooltip={wb.workbook}>
                        {wb.name || wb.workbook}
                      </strong>
                      <span className="rwb-rep-ch-chip">{wb.providersText}</span>
                    </div>
                    <div className="rwb-rep-content-meta rwb-mono-num">
                      {wb.requiredCellCount ? (
                        <span>
                          必检 {wb.requiredCellCount} 格
                          {wb.sheetGroups?.length ? `（${wb.sheetGroups.join('、')}）` : ''}
                        </span>
                      ) : (
                        <span>图表公式全量刷新</span>
                      )}
                      {wb.requiredDateCell ? (
                        <span>
                          日期校验 {wb.requiredDateCell}
                          {wb.maxAgeDays ? ` ≤${wb.maxAgeDays}天` : ''}
                        </span>
                      ) : null}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          ) : null}

          {charts.length ? (
            <div className="rwb-rep-content-group">
              <div className="rwb-rep-content-group-head">
                <h4>原生图表更新</h4>
                <span className="rwb-muted-sm rwb-mono-num">{charts.length} 张</span>
              </div>
              <div className="rwb-rep-content-rows">
                {charts.map((ch) => (
                  <div key={ch.id} className="rwb-rep-content-row">
                    <div className="rwb-rep-content-main">
                      <strong>{ch.title}</strong>
                      <span className="rwb-rep-ch-chip">{ch.chartType}</span>
                    </div>
                    <div className="rwb-rep-content-meta">
                      {[
                        ch.workbook && ch.sheet ? `${ch.workbook} · ${ch.sheet}` : ch.workbook || ch.sheet,
                        ch.series.length ? `序列：${ch.series.join(' / ')}` : '',
                        ch.nativePart || '',
                      ]
                        .filter(Boolean)
                        .join(' · ') || '随底稿同步更新'}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          ) : null}

          {tables.length ? (
            <div className="rwb-rep-content-group">
              <div className="rwb-rep-content-group-head">
                <h4>动态表格更新</h4>
                <span className="rwb-muted-sm rwb-mono-num">{tables.length} 张</span>
              </div>
              <div className="rwb-rep-content-rows">
                {tables.map((tb) => (
                  <div key={tb.id} className="rwb-rep-content-row">
                    <div className="rwb-rep-content-main">
                      <strong>{tb.title}</strong>
                      {tb.filterSummary ? (
                        <span className="rwb-rep-ch-chip">{tb.filterSummary}</span>
                      ) : null}
                    </div>
                    <div className="rwb-rep-content-meta">
                      {[
                        tb.workbook && tb.sheet ? `${tb.workbook} · ${tb.sheet}` : tb.workbook || tb.sheet,
                        tb.columns.length ? `列：${tb.columns.join(' / ')}` : '',
                      ]
                        .filter(Boolean)
                        .join(' · ') || '结构化表格更新'}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          ) : null}

          {narratives.length || fields.length ? (
            <div className="rwb-rep-content-group">
              <div className="rwb-rep-content-group-head">
                <h4>正文段落与报告期字段</h4>
                <span className="rwb-muted-sm rwb-mono-num">
                  {narratives.length} 段{fields.length ? ` · ${fields.length} 字段` : ''}
                </span>
              </div>
              <div className="rwb-rep-narrative-grid">
                {narratives.map((item) => (
                  <div key={item.id} className="rwb-rep-narrative-item">
                    <div className="rwb-rep-narrative-head">
                      <strong>{item.title}</strong>
                      <span className="rwb-muted-sm rwb-mono-num">
                        {item.targetWords ? `~${item.targetWords}字` : item.mode}
                      </span>
                    </div>
                    <span className="rwb-rep-narrative-sub">
                      {[
                        item.mode,
                        item.workbook ? `底稿 ${item.workbook}` : '',
                        item.keywords.length ? `检索词：${item.keywords.slice(0, 4).join('、')}` : '',
                      ]
                        .filter(Boolean)
                        .join(' · ')}
                    </span>
                  </div>
                ))}
                {fields.map((fld) => (
                  <div key={fld.id} className="rwb-rep-narrative-item">
                    <div className="rwb-rep-narrative-head">
                      <strong>{fld.title}</strong>
                      <span className="rwb-muted-sm">自动字段</span>
                    </div>
                    <span className="rwb-rep-narrative-sub">按本期报告区间自动回填</span>
                  </div>
                ))}
              </div>
            </div>
          ) : null}

          {blueprint?.retrieval || blueprint?.forbiddenTerms?.length ? (
            <div className="rwb-rep-blueprint-foot">
              {blueprint.retrieval ? (
                <span>
                  检索策略：{blueprint.retrieval.mode}
                  {blueprint.retrieval.topK ? ` Top ${blueprint.retrieval.topK}` : ''}
                  {blueprint.retrieval.rerankEnabled
                    ? ` + ${blueprint.retrieval.rerankProvider || 'Rerank'}`
                    : ''}
                </span>
              ) : null}
              {blueprint.forbiddenTerms?.length ? (
                <span>合规禁词校验：{blueprint.forbiddenTerms.join(' / ')}</span>
              ) : null}
            </div>
          ) : null}
        </div>
      )}
    </section>
  );
}

export interface ReportSeriesViewProps {
  detail: ReportProjectDetailModel;
  selectedRunId?: string;
  busy?: boolean;
  initialBodyView?: SeriesBodyView;
  hideViewSwitcher?: boolean;
  omitGovernanceTab?: boolean;
  onJumpToGovernance?: () => void;
  onSelectRun?: (runId: string) => void;
  onCancelRun?: (runId: string) => void;
  onUploadArtifact?: ReportsWorkspaceProps['onUploadArtifact'];
  onReviewRun?: ReportsWorkspaceProps['onReviewRun'];
  onFetchBrief?: ReportsWorkspaceProps['onFetchBrief'];
  onOpenDispatch: () => void;
}

export type SeriesBodyView = 'overview' | 'steps' | 'governance';
type GovernanceSubTab = 'collab' | 'quality' | 'delivery' | 'workflow';

export function ReportSeriesView({
  detail,
  selectedRunId,
  busy,
  initialBodyView = 'overview',
  hideViewSwitcher = false,
  omitGovernanceTab = false,
  onJumpToGovernance,
  onSelectRun,
  onCancelRun,
  onUploadArtifact,
  onReviewRun,
  onFetchBrief,
  onOpenDispatch,
}: ReportSeriesViewProps) {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const api = `${readReportsBasePath()}/api/research`;
  const [previewArtifact, setPreviewArtifact] = useState<{ name: string; url: string } | null>(null);
  const [rejectOpen, setRejectOpen] = useState(false);
  const [finalizeOpen, setFinalizeOpen] = useState(false);
  const [correctionOpen, setCorrectionOpen] = useState(false);
  const [briefPrompt, setBriefPrompt] = useState('');
  const [briefLoading, setBriefLoading] = useState(false);
  const [bodyView, setBodyView] = useState<SeriesBodyView>(initialBodyView);
  const [governanceTab, setGovernanceTab] = useState<GovernanceSubTab>('collab');
  const [r4RefreshStatus, setR4RefreshStatus] = useState<R4PeriodicRefreshStatus | null>(null);
  const [uploadingResume, setUploadingResume] = useState(false);

  useEffect(() => {
    setBodyView(initialBodyView);
  }, [initialBodyView]);

  const run: ReportRunDetailModel | null = selectedRunId
    ? detail.runs.find((r) => r.id === selectedRunId) || null
    : detail.runs[0] || null;

  useEffect(() => {
    setPreviewArtifact(null);
    setBriefPrompt('');
  }, [run?.id]);

  const loadR4RefreshStatus = useCallback(async () => {
    if (!run?.id) {
      setR4RefreshStatus(null);
      return;
    }
    try {
      const resp = (await fetchRefreshStatus(api, run.id)) as R4PeriodicRefreshStatus;
      setR4RefreshStatus(resp);
    } catch {
      setR4RefreshStatus(null);
    }
  }, [api, run?.id]);

  useEffect(() => {
    void loadR4RefreshStatus();
  }, [loadR4RefreshStatus]);

  const historical = run?.executionPurpose === 'historical_acceptance';
  const isExternal = run?.executionMode === 'external_harness';
  const isFinalized = run?.finalizationStatus === 'finalized' && !historical;
  const editorRun = run?.trigger === 'editor';
  const canOpenStudio = Boolean(
    run && run.status !== 'cancelled' && run.finalizationStatus !== 'invalidated',
  );
  const canReview = Boolean(run && !editorRun && isExternal && !isFinalized && run.artifacts.length > 0);
  const canUpload = Boolean(run && !editorRun && isExternal && !isFinalized && run.status !== 'cancelled');

  const loadBrief = async (copyAfter = false) => {
    setBriefLoading(true);
    try {
      const brief = await onFetchBrief?.(detail.id, run?.id);
      const text = brief?.clipboard_prompt || '';
      if (text) {
        setBriefPrompt(text);
        if (copyAfter) await copyText(text, '本期生产任务包');
      }
    } finally {
      setBriefLoading(false);
    }
  };

  const openInHarnessBridge = async () => {
    const brief = await onFetchBrief?.(detail.id, run?.id);
    if (!brief?.clipboard_prompt) return;
    globalThis.dispatchEvent?.(
      new CustomEvent('rwb:harness-open', {
        detail: {
          groupId: detail.instituteGroup || 'strategy',
          prompt: brief.clipboard_prompt,
          primarySkill: detail.skillIds?.[0] || '',
          attachedTools: detail.datahubTools || [],
          statusMessage: `固定报告 ${detail.name}（${run?.periodLabel || '本期'}）`,
        },
      }),
    );
  };

  if (!run) {
    return (
      <div className="rwb-stack-md">
        <StateView
          variant="empty"
          title={detail.ready ? '尚无生产记录' : '草稿尚未发布版本'}
          action={
            detail.ready ? (
              <Button variant="primary" size="sm" disabled={busy} onClick={onOpenDispatch}>
                派发首期给外部 Harness
              </Button>
            ) : (
              <a
                className="rwb-button"
                data-variant="primary"
                data-size="sm"
                href={sanitizeHref(reportHref(detail.id, 'configuration'))}
              >
                前往规范页发布 v1
              </a>
            )
          }
        >
          <p>
            {detail.ready
              ? '派发后可由接入 RWB MCP 的 Codex / Claude Code 自动认领并回传报告，也支持手动上传本地产出文件。'
              : '请先在「规范与步骤」页确认章节大纲与交付格式并发布 v1，发布后即可派发或开启定时拉取。'}
          </p>
        </StateView>
        <ExecutionBlueprintSection detail={detail} run={null} />
      </div>
    );
  }

  const correctionMarker = resolveRunCorrectionMarker(run);
  const studioHref = sanitizeHref(`${reportHref(detail.id, 'production', run.id)}&view=edit`);
  const hasSecondaryPeriodActions = Boolean(
    (canReview && canOpenStudio) ||
      canReview ||
      canUpload ||
      (isExternal && !isFinalized) ||
      run.canCancel,
  );
  const showMissingBanner = Boolean(
    run.missing?.length && !(run.status === 'dispatched' && run.artifacts.length === 0),
  );

  const openGovernancePanel = (subTab: GovernanceSubTab = 'workflow') => {
    setGovernanceTab(subTab);
    if (omitGovernanceTab && onJumpToGovernance) onJumpToGovernance();
    else setBodyView('governance');
  };

  const handleStageSelect = (stage: StudioStageId) => {
    if (stage === 'data') setBodyView('steps');
    else if (stage === 'draft') setBodyView('overview');
    else if (stage === 'review') openGovernancePanel('quality');
    else setFinalizeOpen(true);
  };

  const handleDragDropWorkbookResume = async (files: FileList | File[]) => {
    if (!run || !onUploadArtifact) return;
    setUploadingResume(true);
    try {
      const dt = new DataTransfer();
      Array.from(files).forEach((f) => dt.items.add(f));
      await onUploadArtifact(run.id, dt.files, { markReadyForReview: false });
      const firstFile = Array.from(files)[0];
      if (firstFile) {
        await triggerPeriodicRefresh(api, run.id, {
          route: 'excel_upload',
          workbook: firstFile.name,
        }).catch(() => null);
      }
      notifyToast('已补传 .xlsx 底稿并解除卡点，可无缝续跑本期成稿', { tone: 'success' });
      await loadR4RefreshStatus();
    } finally {
      setUploadingResume(false);
    }
  };

  const scheduledAutoDraftEnabled = Boolean(
    r4RefreshStatus?.scheduled_auto_draft
      ? r4RefreshStatus.scheduled_auto_draft.enabled
      : detail.schedule.enabled && detail.schedule.kind !== 'manual',
  );

  const correctionAlert = correctionMarker
    ? {
        kind: correctionMarker.kind,
        summary:
          correctionMarker.kind === 'invalidated'
            ? '上游引用或原件校验已失效，请确认来源更正影响（已定稿不可覆写）'
            : '检测到上游来源更正待复核，点击定位受影响段落或派生修订版',
        wholeReportReview: correctionMarker.kind === 'invalidated',
      }
    : null;

  const complianceBlockers = (run.missing || [])
    .filter((item) => /占位符|禁用词|placeholder|forbidden|日期/i.test(String(item)))
    .map((item, idx) => ({
      code: `missing_${idx}`,
      label: String(item),
      severity: 'blocker' as const,
    }));

  return (
    <div className="rwb-stack-md">
      {/* Hidden upload input shared by overflow/empty upload triggers */}
      {canUpload ? (
        <input
          ref={fileInputRef}
          type="file"
          multiple
          hidden
          accept=".md,.html,.htm,.pdf,.docx,.xlsx,.pptx,.png,.jpg,.jpeg,.svg,.csv,.json,.txt"
          onChange={(e) => {
            if (e.target.files?.length) {
              void onUploadArtifact?.(run.id, e.target.files, { markReadyForReview: true });
              e.target.value = '';
            }
          }}
        />
      ) : null}

      {/* Calm Period Hero Row */}
      <div className="rwb-rep-hero">
        <div className="rwb-action-row">
          <h2 className="rwb-mono-num">{run.periodLabel}</h2>
          {correctionMarker ? (
            <span
              className={`rwb-rep-correction-hint is-${correctionMarker.tone}`}
              data-report-correction-hint={correctionMarker.kind}
            >
              {correctionMarker.label}
            </span>
          ) : (
            <Badge size="sm" tone={runStatusTone(run.status)}>
              {run.statusLabel}
            </Badge>
          )}
          {historical ? <Badge size="sm" tone="warning">历史归档</Badge> : null}
          {detail.runs.length > 1 ? (
            <Select
              aria-label="选择生产记录"
              data-report-run-select=""
              value={run.id}
              onChange={(e) => onSelectRun?.(e.target.value)}
            >
              {detail.runs.map((item) => (
                <option key={item.id} value={item.id}>
                  {`${item.periodLabel} · v${item.version} · ${item.statusLabel}`}
                </option>
              ))}
            </Select>
          ) : null}
        </div>

        <div className="rwb-action-row">
          <Button
            size="sm"
            variant="secondary"
            disabled={busy}
            data-generate-new-period=""
            onClick={onOpenDispatch}
          >
            <ShellIcon name="plus" />
            <span>生成新一期</span>
          </Button>
          {canReview ? (
            <Button
              size="sm"
              variant="primary"
              disabled={busy}
              data-approve-report-run={run.id}
              onClick={() => setFinalizeOpen(true)}
            >
              <ShellIcon name="check" />
              <span>定稿与交付</span>
            </Button>
          ) : canOpenStudio ? (
            <a className="rwb-button rwb-button--sm rwb-button--primary" href={studioHref}>
              <ShellIcon name="edit" />
              <span>打开文档工作室</span>
            </a>
          ) : null}

          {hasSecondaryPeriodActions ? (
            <details className="rwb-rep-overflow" data-report-run-overflow="">
              <summary
                className="rwb-rep-overflow-btn"
                aria-label="本期更多操作"
                data-tooltip="本期操作"
              >
                <ShellIcon name="more" />
              </summary>
              <div className="rwb-rep-overflow-menu" role="menu" aria-label="本期操作">
                {canReview && canOpenStudio ? (
                  <a
                    role="menuitem"
                    className="rwb-rep-overflow-item"
                    href={studioHref}
                    onClick={(e) => e.currentTarget.closest('details')?.removeAttribute('open')}
                  >
                    <ShellIcon name="edit" />
                    <span>打开文档工作室</span>
                  </a>
                ) : null}
                {canReview ? (
                  <button
                    type="button"
                    role="menuitem"
                    className="rwb-rep-overflow-item"
                    disabled={busy}
                    data-reject-report-run={run.id}
                    onClick={(e) => {
                      e.currentTarget.closest('details')?.removeAttribute('open');
                      setRejectOpen(true);
                    }}
                  >
                    <ShellIcon name="undo" />
                    <span>退回并重派</span>
                  </button>
                ) : null}
                {canUpload ? (
                  <button
                    type="button"
                    role="menuitem"
                    className="rwb-rep-overflow-item"
                    disabled={busy}
                    data-upload-report-artifact={run.id}
                    onClick={(e) => {
                      e.currentTarget.closest('details')?.removeAttribute('open');
                      fileInputRef.current?.click();
                    }}
                  >
                    <ShellIcon name="shareUp" />
                    <span>上传本期产物</span>
                  </button>
                ) : null}
                {isExternal && !isFinalized ? (
                  <button
                    type="button"
                    role="menuitem"
                    className="rwb-rep-overflow-item"
                    onClick={(e) => {
                      e.currentTarget.closest('details')?.removeAttribute('open');
                      void openInHarnessBridge();
                    }}
                  >
                    <ShellIcon name="terminal" />
                    <span>Harness 派发</span>
                  </button>
                ) : null}
                {run.canCancel ? (
                  <button
                    type="button"
                    role="menuitem"
                    className="rwb-rep-overflow-item is-danger"
                    disabled={busy}
                    data-cancel-report-run={run.id}
                    onClick={(e) => {
                      e.currentTarget.closest('details')?.removeAttribute('open');
                      onCancelRun?.(run.id);
                    }}
                  >
                    <ShellIcon name="close" />
                    <span>取消本次</span>
                  </button>
                ) : null}
              </div>
            </details>
          ) : null}
        </div>
      </div>

      {/* Phase R-4 compact 4-stage topbar progress + missing-Wind dropzone + on-demand single-line alerts */}
      <div data-report-mainline="">
        <StudioStageProgressBar
          runStatus={run.status}
          finalizationStatus={run.finalizationStatus}
          dataStatus={run.dataStatus}
          hasArtifacts={run.artifacts.length > 0}
          isFinalized={isFinalized}
          onSelectStage={handleStageSelect}
          workbookBlocker={r4RefreshStatus?.workbook_blocker || null}
          uploadingWorkbook={uploadingResume}
          onUploadWorkbookResume={canUpload ? handleDragDropWorkbookResume : undefined}
          correctionAlert={correctionAlert}
          complianceBlockers={complianceBlockers}
          onOpenCorrectionCenter={() => setCorrectionOpen(true)}
          onDeriveRevision={() => setCorrectionOpen(true)}
          onOpenFinalizeDrawer={() => setFinalizeOpen(true)}
          onOpenGovernanceDrawer={() => openGovernancePanel('workflow')}
          scheduledAutoDraftEnabled={scheduledAutoDraftEnabled}
        />
      </div>

      {/* Single compact contextual note when relevant */}
      {run.revisionNotes ? (
        <StatusBanner tone="warning" title="修订要求">
          {run.revisionNotes}
        </StatusBanner>
      ) : isFinalized ? (
        <StatusBanner tone="success" title="已正式定稿">
          {run.reviewedAtLabel ? `定稿时间：${run.reviewedAtLabel}` : '交付文件校验摘要已锁定。'}
          {run.reviewNotes ? ` · ${run.reviewNotes}` : ''}
        </StatusBanner>
      ) : !isExternal ? (
        <StatusBanner tone="info" title="历史记录（只读）">
          该记录来自旧版内置引擎，仅保留归档回看；新期请通过右上角「派发本期」执行。
        </StatusBanner>
      ) : null}

      {/* Clean single-level view switcher */}
      {!hideViewSwitcher ? (
        <div className="rwb-re-subtab-bar rwb-rep-view-bar">
          <SegmentedControl
            label="本期视图"
            hideLegend
            size="sm"
            value={bodyView}
            options={
              omitGovernanceTab
                ? [
                    { value: 'overview', label: '概览与产物' },
                    { value: 'steps', label: '执行步骤' },
                  ]
                : [
                    { value: 'overview', label: '概览与产物' },
                    { value: 'steps', label: '执行步骤' },
                    { value: 'governance', label: '高级治理' },
                  ]
            }
            onChange={(val) => setBodyView(val as SeriesBodyView)}
          />
        </div>
      ) : null}

      {/* View 1 (DEFAULT): Calm deliverables + 3-route refresh + concise gap/warning only */}
      {bodyView === 'overview' && (
        <div className="rwb-stack-md" data-report-series-overview="">
          {run.summary ? (
            <p className="rwb-rep-overview-summary">{run.summary}</p>
          ) : null}

          <PeriodicRefreshCard
            runId={run.id}
            canUpload={Boolean(canUpload)}
            isFinalized={isFinalized}
            onTriggerUpload={() => fileInputRef.current?.click()}
          />

          <section className="rwb-rep-pane">
            <header className="rwb-rep-pane-head">
              <h3>交付产物</h3>
              <span className="rwb-muted-sm rwb-mono-num">
                {run.artifacts.length ? `${run.artifacts.length} 份` : run.deliveryStatusLabel}
              </span>
            </header>
            {run.artifacts.length ? (
              <ul className="report-output-files">
                {run.artifacts.map((file, idx) => (
                  <li key={`${file.name}-${idx}`}>
                    <div className="rwb-stack-xs">
                      <strong data-tooltip={file.name}>{file.name}</strong>
                      <span className="rwb-muted-sm rwb-mono-num">
                        {[file.format?.toUpperCase(), file.sizeLabel, file.source].filter(Boolean).join(' · ')}
                      </span>
                    </div>
                    <div className="rwb-action-row">
                      {file.valid && file.previewUrl ? (
                        <Button
                          size="sm"
                          variant={previewArtifact?.name === file.name ? 'secondary' : 'ghost'}
                          onClick={() =>
                            setPreviewArtifact(
                              previewArtifact?.name === file.name
                                ? null
                                : { name: file.name, url: file.previewUrl! },
                            )
                          }
                        >
                          {previewArtifact?.name === file.name ? '收起预览' : '预览'}
                        </Button>
                      ) : null}
                      {file.valid && file.url ? (
                        <a className="rwb-button" data-size="sm" data-variant="ghost" href={sanitizeHref(file.url)}>
                          <ShellIcon name="download" />
                          <span>下载</span>
                        </a>
                      ) : (
                        <span className="rwb-muted-sm">暂不可下载</span>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            ) : (
              <div className="rwb-report-empty-box">
                <p className="rwb-muted-sm">
                  等待外部 Harness Agent 回传交付物（必需格式：{detail.deliveryFormats.join(' · ')}）。
                </p>
                {canUpload ? (
                  <Button size="sm" variant="secondary" onClick={() => fileInputRef.current?.click()}>
                    上传本地产物
                  </Button>
                ) : null}
              </div>
            )}

            {run.invalid ? (
              <StatusBanner tone="warning">所选记录的完整性校验未通过或已失效，下载已暂停。</StatusBanner>
            ) : null}

            {previewArtifact ? (
              <div className="rwb-rep-preview-section">
                <div className="rwb-rep-pane-head">
                  <h3>预览 · {previewArtifact.name}</h3>
                  <div className="rwb-action-row">
                    <a
                      className="rwb-button"
                      data-size="sm"
                      data-variant="ghost"
                      target="_blank"
                      rel="noopener noreferrer"
                      href={sanitizeHref(previewArtifact.url)}
                    >
                      新窗口打开
                    </a>
                    <Button size="sm" variant="ghost" onClick={() => setPreviewArtifact(null)}>
                      收起
                    </Button>
                  </div>
                </div>
                <iframe
                  className="rwb-report-preview-frame"
                  title={`预览 ${previewArtifact.name}`}
                  src={sanitizeHref(previewArtifact.url)}
                  sandbox="allow-same-origin"
                />
              </div>
            ) : null}
          </section>

          {showMissingBanner ? (
            <StatusBanner tone="warning" title="待补齐项">
              {(run.missing || []).join(' · ')}
            </StatusBanner>
          ) : null}
        </div>
      )}

      {/* View 2: On-demand steps checklist + provenance metadata + prompt */}
      {bodyView === 'steps' && (
        <div className="rwb-stack-md" data-report-series-steps="">
          <ExecutionBlueprintSection detail={detail} run={run} />

          <section className="rwb-rep-pane">
            <header className="rwb-rep-pane-head">
              <h3>生产元数据与取证</h3>
            </header>
            <dl className="rwb-detail-facts">
              <div>
                <dt>Run ID</dt>
                <dd className="rwb-rep-id-cell">
                  <span className="rwb-mono-sm" data-tooltip={run.id}>
                    {formatShortRunId(run.id)}
                  </span>
                  <button
                    type="button"
                    className="rwb-rep-inline-btn rwb-rep-copy-mini"
                    onClick={() => void copyText(run.id, 'Run ID')}
                  >
                    复制
                  </button>
                </dd>
              </div>
              <div>
                <dt>锁定版本</dt>
                <dd className="rwb-mono-num">v{run.version}</dd>
              </div>
              <div>
                <dt>触发方式</dt>
                <dd>{run.trigger || 'manual'}</dd>
              </div>
              <div>
                <dt>执行 Agent</dt>
                <dd>{run.agentName || '待认领'}</dd>
              </div>
              <div>
                <dt>最近更新</dt>
                <dd className="rwb-mono-num">{run.updatedAtLabel || '—'}</dd>
              </div>
              {run.webhookDelivery ? (
                <div>
                  <dt>Webhook 投递</dt>
                  <dd className="rwb-mono-num">
                    {run.webhookDelivery.status}
                    {run.webhookDelivery.statusCode ? ` (${run.webhookDelivery.statusCode})` : ''}
                  </dd>
                </div>
              ) : null}
            </dl>

            {run.evidence?.length ? (
              <div className="rwb-stack-xs rwb-report-evidence-list">
                <strong className="rwb-muted-sm">数据源取证记录</strong>
                {run.evidence.map((ev, idx) => (
                  <div key={`ev-${idx}`} className="rwb-report-hairline-row rwb-report-evidence-row">
                    <span className="rwb-mono-sm">{ev.tool || ev.source}</span>
                    <span className="rwb-muted-sm">{[ev.asOf, ev.note].filter(Boolean).join(' · ')}</span>
                  </div>
                ))}
              </div>
            ) : null}
          </section>

          <details
            className="report-original-evidence"
            onToggle={(e) => {
              if ((e.target as HTMLDetailsElement).open && !briefPrompt) {
                void loadBrief(false);
              }
            }}
          >
            <summary>
              <ShellIcon name="chevronDown" className="report-evidence-chevron" />
              <span>查看本期完整任务包 Prompt（rwb-report-dispatch-v1）</span>
            </summary>
            <div className="rwb-stack-sm">
              {briefPrompt ? (
                <pre className="rwb-pre-code">{briefPrompt}</pre>
              ) : (
                <p className="rwb-muted-sm">{briefLoading ? '正在编译任务包…' : '展开自动加载任务包。'}</p>
              )}
            </div>
          </details>
        </div>
      )}

      {/* View 3: On-demand governance suite (all 6 run & workflow panels preserved) */}
      {bodyView === 'governance' && (
        <div className="rwb-stack-md" data-report-advanced-policy="">
          <div className="rwb-re-subtab-bar">
            <SegmentedControl
              label="高级治理面板"
              hideLegend
              size="sm"
              value={governanceTab}
              options={[
                { value: 'collab', label: '协作与控制' },
                { value: 'quality', label: '质检审阅' },
                { value: 'delivery', label: '权限与交付' },
                { value: 'workflow', label: '流程策略' },
              ]}
              onChange={(val) => setGovernanceTab(val as GovernanceSubTab)}
            />
          </div>

          {governanceTab === 'collab' && (
            <div className="rwb-stack-md">
              <RunCollaborationSection runId={run.id} locked={isFinalized} />
              <RunProductionControlSection runId={run.id} />
            </div>
          )}

          {governanceTab === 'quality' && (
            <RunQualityReviewSection runId={run.id} locked={isFinalized} />
          )}

          {governanceTab === 'delivery' && (
            <div className="rwb-stack-md">
              <RunDeliveryExecutionSection runId={run.id} workflowId={detail.id} />
              <RunAccessCollabSection runId={run.id} locked={isFinalized} />
              <RunKnowledgeIngestSection runId={run.id} />
            </div>
          )}

          {governanceTab === 'workflow' && (
            <div className="rwb-stack-md">
              <WorkflowOrchestrationSection
                workflowId={detail.id}
                blocks={detail.blocks.map((b, i) => ({ id: b.id || `sec_${i + 1}`, title: b.title }))}
              />
              <WorkflowProductionControlSection workflowId={detail.id} />
              <WorkflowQualityPolicySection workflowId={detail.id} />
              <WorkflowAccessPolicySection workflowId={detail.id} />
              <WorkflowDeliveryPlansSection workflowId={detail.id} />
              <WorkflowKnowledgePolicySection workflowId={detail.id} />
            </div>
          )}
        </div>
      )}

      <RejectReviewModal
        open={rejectOpen}
        busy={busy}
        onClose={() => setRejectOpen(false)}
        onConfirm={(notes, redispatch) =>
          onReviewRun?.(run.id, { decision: 'reject', notes, redispatch })
        }
      />

      <FinalizeDeliveryDrawer
        open={finalizeOpen}
        api={api}
        runId={run.id}
        runTitle={detail.name}
        periodLabel={run.periodLabel}
        isFinalized={isFinalized}
        canFinalize={Boolean(canReview || (!isFinalized && run.artifacts.length > 0))}
        onClose={() => setFinalizeOpen(false)}
        onFinalizeOnly={async () => {
          await onReviewRun?.(run.id, { decision: 'approve' });
          await loadR4RefreshStatus();
        }}
        onAfterDelivered={() => {
          void loadR4RefreshStatus();
        }}
      />

      <ReportCorrectionCenterModal
        open={correctionOpen}
        api={api}
        runId={run.id}
        runTitle={`${detail.name} · ${run.periodLabel}`}
        isFinalized={isFinalized}
        onClose={() => setCorrectionOpen(false)}
        onDerivedRevision={(newRunId) => onSelectRun?.(newRunId)}
        onJumpToDelivery={() => openGovernancePanel('delivery')}
      />
    </div>
  );
}

export function ReportSeriesHistoryView({
  detail,
  busy,
  onSelectRun,
  onCancelRun,
}: {
  detail: ReportProjectDetailModel;
  busy?: boolean;
  onSelectRun?: (runId: string) => void;
  onCancelRun?: (runId: string) => void;
}) {
  return (
    <div className="rwb-rep-split">
      <section className="rwb-rep-pane">
        <header className="rwb-rep-pane-head">
          <h3>历期生产与定稿记录</h3>
          <span className="rwb-muted-sm rwb-mono-num">{detail.runs.length}</span>
        </header>
        {detail.runs.length ? (
          <div className="rwb-stack-xs">
            {detail.runs.map((run) => {
              const marker = resolveRunCorrectionMarker(run);
              return (
                <div key={run.id} className="rwb-list-row rwb-report-hairline-row">
                  <div className="rwb-stack-xs">
                    <div className="rwb-action-row">
                      <strong className="rwb-mono-num">{run.periodLabel}</strong>
                      {marker ? (
                        <span
                          className={`rwb-rep-correction-hint is-${marker.tone}`}
                          data-report-correction-hint={marker.kind}
                        >
                          {marker.label}
                        </span>
                      ) : run.finalizationStatus === 'finalized' ? (
                        <Badge size="sm" tone="success">
                          正式定稿
                        </Badge>
                      ) : (
                        <span className="rwb-muted-sm">{run.statusLabel}</span>
                      )}
                    </div>
                    <span className="rwb-muted-sm rwb-mono-num">
                      {[
                        `v${run.version}`,
                        run.agentName || run.trigger,
                        `${run.artifacts.length} 文件`,
                        run.updatedAtLabel,
                      ]
                        .filter(Boolean)
                        .join(' · ')}
                    </span>
                  </div>
                  <div className="rwb-action-row">
                    {run.canCancel ? (
                      <button
                        type="button"
                        className="rwb-rep-inline-btn"
                        disabled={busy}
                        data-cancel-report-run={run.id}
                        onClick={() => onCancelRun?.(run.id)}
                      >
                        取消
                      </button>
                    ) : null}
                    <a
                      className="rwb-rep-enter-link"
                      data-report-workflow-detail={detail.id}
                      href={sanitizeHref(reportHref(detail.id, 'production', run.id))}
                      onClick={() => onSelectRun?.(run.id)}
                    >
                      <span>查看</span>
                      <ShellIcon name="chevronRight" />
                    </a>
                  </div>
                </div>
              );
            })}
          </div>
        ) : (
          <p className="rwb-muted-sm">尚无生产记录。</p>
        )}
      </section>

      <aside className="rwb-rep-pane rwb-rep-pane-side">
        <header className="rwb-rep-pane-head">
          <h3>历史只读归档</h3>
          <span className="rwb-muted-sm rwb-mono-num">{detail.historicalArtifacts.length}</span>
        </header>
        {detail.historicalArtifacts.length ? (
          <div className="rwb-stack-xs">
            {detail.historicalArtifacts.map((art, idx) => (
              <div key={`${art.name}-${idx}`} className="rwb-list-row rwb-report-hairline-row">
                <strong data-tooltip={art.name}>{art.name}</strong>
                <span className="rwb-muted-sm rwb-mono-num">{art.sizeLabel}</span>
              </div>
            ))}
          </div>
        ) : (
          <p className="rwb-muted-sm">尚无历史迁移归档文件。</p>
        )}
      </aside>
    </div>
  );
}
