import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Badge,
  Button,
  GlassModal,
  SegmentedControl,
  Select,
  StateView,
  StatusBanner,
  ToggleSwitch,
} from '../components';
import { ShellIcon } from '../icons';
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
  gateTone,
  reportHref,
  runStatusTone,
  stepStatusDotTone,
} from './report-workspace-helpers';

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
  onSelectRun?: (runId: string) => void;
  onCancelRun?: (runId: string) => void;
  onUploadArtifact?: ReportsWorkspaceProps['onUploadArtifact'];
  onReviewRun?: ReportsWorkspaceProps['onReviewRun'];
  onFetchBrief?: ReportsWorkspaceProps['onFetchBrief'];
  onOpenDispatch: () => void;
}

export function ReportSeriesView({
  detail,
  selectedRunId,
  busy,
  onSelectRun,
  onCancelRun,
  onUploadArtifact,
  onReviewRun,
  onFetchBrief,
  onOpenDispatch,
}: ReportSeriesViewProps) {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [previewArtifact, setPreviewArtifact] = useState<{ name: string; url: string } | null>(null);
  const [rejectOpen, setRejectOpen] = useState(false);
  const [briefPrompt, setBriefPrompt] = useState('');
  const [briefLoading, setBriefLoading] = useState(false);
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [advancedPanel, setAdvancedPanel] = useState<'collab' | 'quality' | 'delivery' | 'workflow'>(
    'collab',
  );

  const run: ReportRunDetailModel | null = selectedRunId
    ? detail.runs.find((r) => r.id === selectedRunId) || null
    : detail.runs[0] || null;

  useEffect(() => {
    const previewable = (run?.artifacts || []).filter((a) => a.valid && a.previewUrl);
    const preferred =
      previewable.find((a) => a.format === 'html' || a.format === 'pdf') || previewable[0];
    setPreviewArtifact(
      preferred?.previewUrl ? { name: preferred.name, url: preferred.previewUrl } : null,
    );
    setBriefPrompt('');
  }, [run?.id]);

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

  const openAdvancedSection = (tab: 'collab' | 'quality' | 'delivery' | 'workflow') => {
    setAdvancedPanel(tab);
    setAdvancedOpen(true);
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
  const gapCount = (run.missing || []).length;
  const workbookCount = detail.workbookPolicies?.length || 0;
  const evidenceCount = run.evidence?.length || 0;
  const dataMetaParts = [
    workbookCount ? `${workbookCount} 份底稿` : null,
    evidenceCount ? `${evidenceCount} 条取证` : null,
    gapCount ? `缺口 ${gapCount} 项` : '无显式缺口',
  ].filter(Boolean);
  const editMetaParts = [
    `v${run.version}`,
    run.revisionOf ? '派生修订' : null,
    run.agentName || run.trigger || null,
  ].filter(Boolean);
  const qualityMetaParts = [
    run.qualityStatusLabel || null,
    run.reviewedAtLabel ? `审阅 ${run.reviewedAtLabel}` : null,
  ].filter(Boolean);
  const deliveryMetaParts = [
    `${run.artifacts.length} 份文件`,
    run.webhookDelivery ? `投递 ${run.webhookDelivery.status}` : null,
    isFinalized ? '可沉淀知识库' : '定稿后沉淀',
  ].filter(Boolean);
  const studioHref = sanitizeHref(`${reportHref(detail.id, 'production', run.id)}&view=edit`);

  return (
    <div className="rwb-stack-md">
      <div className="rwb-rep-period-bar">
        <div className="rwb-action-row">
          <h2 className="rwb-mono-num">{run.periodLabel}</h2>
          {canOpenStudio && (
            <a className="rwb-button rwb-button--sm rwb-button--primary" href={studioHref}>
              <ShellIcon name="edit" />
              <span>打开文档工作室</span>
            </a>
          )}
          <Badge size="sm" tone={runStatusTone(run.status)}>
            {run.statusLabel}
          </Badge>
          {correctionMarker ? (
            <span
              className={`rwb-rep-correction-hint is-${correctionMarker.tone}`}
              data-report-correction-hint={correctionMarker.kind}
            >
              {correctionMarker.label}
            </span>
          ) : null}
          {run.agentName ? <span className="rwb-rep-ver rwb-mono-num">{run.agentName}</span> : null}
          {historical ? <Badge size="sm" tone="warning">历史验收归档</Badge> : null}
        </div>
        {detail.runs.length > 1 ? (
          <label className="report-record-select">
            <span>期次</span>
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
          </label>
        ) : null}
      </div>

      {/* Default 4-Step Mainline (Governance Denoising) */}
      <ol className="rwb-rep-mainline" aria-label="四步生产主线" data-report-mainline="">
        <li className="rwb-rep-mainline-step" data-report-mainline-step="data">
          <div className="rwb-rep-mainline-head">
            <span className="rwb-rep-mainline-title">
              <span className="rwb-rep-mainline-num">1.</span>
              <span>数据与底稿</span>
            </span>
            <span className={`rwb-rep-mainline-status is-${gateTone(run.dataStatus)}`}>
              {run.dataStatusLabel}
            </span>
          </div>
          <p className="rwb-rep-mainline-meta" data-tooltip={dataMetaParts.join(' · ')}>
            {dataMetaParts.join(' · ')}
          </p>
        </li>

        <li className="rwb-rep-mainline-step" data-report-mainline-step="edit">
          <div className="rwb-rep-mainline-head">
            <span className="rwb-rep-mainline-title">
              <span className="rwb-rep-mainline-num">2.</span>
              <span>编辑与修订</span>
            </span>
            <span className={`rwb-rep-mainline-status is-${correctionMarker ? correctionMarker.tone : runStatusTone(run.status)}`}>
              {correctionMarker ? correctionMarker.label : run.statusLabel}
            </span>
          </div>
          <p className="rwb-rep-mainline-meta" data-tooltip={editMetaParts.join(' · ')}>
            {editMetaParts.join(' · ')}
          </p>
          {canOpenStudio ? (
            <div className="rwb-rep-mainline-actions">
              <a className="rwb-rep-inline-btn" href={studioHref}>
                进入工作室
              </a>
            </div>
          ) : null}
        </li>

        <li className="rwb-rep-mainline-step" data-report-mainline-step="quality">
          <div className="rwb-rep-mainline-head">
            <span className="rwb-rep-mainline-title">
              <span className="rwb-rep-mainline-num">3.</span>
              <span>质检与定稿</span>
            </span>
            <span className={`rwb-rep-mainline-status is-${gateTone(run.finalizationStatus)}`}>
              {run.finalizationStatusLabel}
            </span>
          </div>
          <p className="rwb-rep-mainline-meta" data-tooltip={qualityMetaParts.join(' · ') || '待质检复核'}>
            {qualityMetaParts.join(' · ') || '待质检复核'}
          </p>
          <div className="rwb-rep-mainline-actions">
            <button
              type="button"
              className="rwb-rep-inline-btn"
              onClick={() => openAdvancedSection('quality')}
            >
              质检明细
            </button>
          </div>
        </li>

        <li className="rwb-rep-mainline-step" data-report-mainline-step="delivery">
          <div className="rwb-rep-mainline-head">
            <span className="rwb-rep-mainline-title">
              <span className="rwb-rep-mainline-num">4.</span>
              <span>交付与沉淀</span>
            </span>
            <span className={`rwb-rep-mainline-status is-${gateTone(run.deliveryStatus)}`}>
              {run.deliveryStatusLabel}
            </span>
          </div>
          <p className="rwb-rep-mainline-meta" data-tooltip={deliveryMetaParts.join(' · ')}>
            {deliveryMetaParts.join(' · ')}
          </p>
          <div className="rwb-rep-mainline-actions">
            <button
              type="button"
              className="rwb-rep-inline-btn"
              onClick={() => openAdvancedSection('delivery')}
            >
              交付与入库
            </button>
          </div>
        </li>
      </ol>

      {run.revisionNotes ? (
        <StatusBanner tone="warning" title="本轮修订要求">
          {run.revisionNotes}
        </StatusBanner>
      ) : null}

      {isFinalized ? (
        <StatusBanner tone="success" title="本期已正式定稿">
          {run.reviewedAtLabel ? `定稿时间：${run.reviewedAtLabel}` : '交付文件校验摘要已锁定。'}
          {run.reviewNotes ? ` · 备注：${run.reviewNotes}` : ''}
        </StatusBanner>
      ) : null}

      {!isExternal ? (
        <StatusBanner
          tone="info"
          title="历史遗留运行记录（只读）"
          actions={
            detail.ready ? (
              <Button size="sm" variant="secondary" disabled={busy} onClick={onOpenDispatch}>
                派发新一期给外部 Harness
              </Button>
            ) : undefined
          }
        >
          该记录来自旧版内置执行引擎，仅保留归档回看；新期报告统一派发给外部 Harness Agent（Codex / Claude Code 等）执行并回传。
        </StatusBanner>
      ) : null}

      {isExternal && !isFinalized ? (
        <div className="rwb-rep-action-strip">
          <div className="rwb-action-row">
            {canReview ? (
              <>
                <Button
                  size="sm"
                  variant="primary"
                  disabled={busy}
                  data-approve-report-run={run.id}
                  onClick={() => void onReviewRun?.(run.id, { decision: 'approve' })}
                >
                  <ShellIcon name="check" />
                  <span>正式定稿</span>
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={busy}
                  data-reject-report-run={run.id}
                  onClick={() => setRejectOpen(true)}
                >
                  退回并重派
                </Button>
              </>
            ) : null}
            {canUpload ? (
              <>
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
                <Button
                  size="sm"
                  variant={canReview ? 'ghost' : 'secondary'}
                  disabled={busy}
                  data-upload-report-artifact={run.id}
                  onClick={() => fileInputRef.current?.click()}
                >
                  <ShellIcon name="shareUp" />
                  <span>上传本期产物</span>
                </Button>
              </>
            ) : null}
            <Button size="sm" variant="ghost" onClick={() => void openInHarnessBridge()}>
              <ShellIcon name="terminal" />
              <span>Harness 派发</span>
            </Button>
          </div>
          {run.canCancel ? (
            <Button
              size="sm"
              variant="ghost"
              disabled={busy}
              data-cancel-report-run={run.id}
              onClick={() => onCancelRun?.(run.id)}
            >
              取消本次
            </Button>
          ) : null}
        </div>
      ) : null}

      <ExecutionBlueprintSection detail={detail} run={run} />

      <div className="rwb-rep-split">
        <section className="rwb-rep-pane">
          <header className="rwb-rep-pane-head">
            <h3>本期交付产物</h3>
            <span className="rwb-muted-sm">{run.deliveryStatusLabel}</span>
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
                        {previewArtifact?.name === file.name ? '收起预览' : '页内预览'}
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
                  手动上传本地产物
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

        <aside className="rwb-rep-pane rwb-rep-pane-side">
          <header className="rwb-rep-pane-head">
            <h3>生产元数据与取证</h3>
          </header>
          {run.summary ? (
            <div className="rwb-report-summary-box">
              <p>{run.summary}</p>
            </div>
          ) : null}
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
        </aside>
      </div>

      {run.missing?.length &&
      !(run.status === 'dispatched' && run.artifacts.length === 0) ? (
        <StatusBanner tone="warning" title="待补齐项">
          <ul>
            {run.missing.map((gap, idx) => (
              <li key={`gap-${idx}`}>{gap}</li>
            ))}
          </ul>
        </StatusBanner>
      ) : null}

      {/* On-Demand Collapsible Advanced Policy (folds 6 heavy governance panels) */}
      <details
        className="rwb-rep-advanced-policy"
        data-report-advanced-policy=""
        open={advancedOpen}
        onToggle={(e) => setAdvancedOpen((e.currentTarget as HTMLDetailsElement).open)}
      >
        <summary className="rwb-rep-advanced-summary">
          <span className="rwb-rep-advanced-summary-title">
            <ShellIcon name="chevronDown" className="rwb-rep-advanced-chevron" />
            <span>高级策略</span>
          </span>
          <span className="rwb-rep-advanced-summary-desc">
            协作编排 · 生产控制 · 质检审阅 · 权限 ACL · 交付与知识入库
          </span>
        </summary>
        <div className="rwb-rep-advanced-body">
          <div className="rwb-re-subtab-bar">
            <SegmentedControl
              label="高级策略面板"
              hideLegend
              size="sm"
              value={advancedPanel}
              options={[
                { value: 'collab', label: '协作与控制' },
                { value: 'quality', label: '质检审阅' },
                { value: 'delivery', label: '权限与交付' },
                { value: 'workflow', label: '流程策略' },
              ]}
              onChange={(val) =>
                setAdvancedPanel(val as 'collab' | 'quality' | 'delivery' | 'workflow')
              }
            />
          </div>

          {advancedPanel === 'collab' && (
            <div className="rwb-stack-md">
              <RunCollaborationSection runId={run.id} locked={isFinalized} />
              <RunProductionControlSection runId={run.id} />
            </div>
          )}

          {advancedPanel === 'quality' && (
            <RunQualityReviewSection runId={run.id} locked={isFinalized} />
          )}

          {advancedPanel === 'delivery' && (
            <div className="rwb-stack-md">
              <RunDeliveryExecutionSection runId={run.id} workflowId={detail.id} />
              <RunAccessCollabSection runId={run.id} locked={isFinalized} />
              <RunKnowledgeIngestSection runId={run.id} />
            </div>
          )}

          {advancedPanel === 'workflow' && (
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
      </details>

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

      <RejectReviewModal
        open={rejectOpen}
        busy={busy}
        onClose={() => setRejectOpen(false)}
        onConfirm={(notes, redispatch) =>
          onReviewRun?.(run.id, { decision: 'reject', notes, redispatch })
        }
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
                      <span className="rwb-muted-sm">{run.statusLabel}</span>
                      {run.finalizationStatus === 'finalized' ? (
                        <Badge size="sm" tone="success">
                          正式定稿
                        </Badge>
                      ) : null}
                      {marker ? (
                        <span
                          className={`rwb-rep-correction-hint is-${marker.tone}`}
                          data-report-correction-hint={marker.kind}
                        >
                          {marker.label}
                        </span>
                      ) : null}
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
