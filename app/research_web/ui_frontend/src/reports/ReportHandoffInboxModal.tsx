import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Badge,
  Button,
  GlassModal,
  StateView,
  StatusBanner,
  Tabs,
  notifyToast,
} from '../components';
import { ShellIcon } from '../icons';
import { SafeMarkdown, sanitizeHref } from '../workspace-utils';
import type { ReportCreatePreset } from '../ReportCreateModal';
import {
  createReportHandoffDraft,
  isRouteNotMountedError,
  listReportHandoffDrafts,
  previewReportHandoff,
  reportRequest,
  type DraftHandoffPayload,
  type HandoffDeclaredGap,
  type HandoffEvidenceItem,
  type HandoffNormalizedSection,
  type Period,
  type ReportHandoffDraftResponse,
  type ReportHandoffPreviewResponse,
} from '../report-editor-api';
import {
  logicDraftToHandoffPayload,
  type LogicDraftHandoffPayload,
} from './report-workspace-helpers';

export interface ReportHandoffInboxModalProps {
  open: boolean;
  base: string;
  incomingDraft?: LogicDraftHandoffPayload | null;
  handoffPayload?: DraftHandoffPayload | null;
  workflowId?: string | null;
  onClose: () => void;
  onCreated: (created: {
    runId: string;
    workflowId: string;
    editorUrl: string;
    period?: Period;
  }) => void;
  onDismissIncoming?: () => void;
  onFallbackCreate?: (preset: ReportCreatePreset) => void;
}

const SOURCE_KIND_LABELS: Record<string, string> = {
  strategy_run: '策略实验',
  pit_cockpit: 'PIT 策略驾驶舱',
  logic_thesis: '逻辑主线',
  experiment: '策略回测实验',
  dossier: '研究档案',
  observation: '资产观察',
  framework: '研究框架',
};

function makeRequestId(payload: DraftHandoffPayload, suffix = ''): string {
  const cleanSource = `${payload.source_kind}_${payload.source_run_id}`
    .replace(/[^a-zA-Z0-9_-]+/g, '-')
    .slice(0, 64);
  const rand =
    typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
      ? crypto.randomUUID().slice(0, 12)
      : `${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;
  return `req_${cleanSource}_${rand}${suffix ? `_${suffix}` : ''}`.slice(0, 128);
}

function buildLocalFallbackPreview(payload: DraftHandoffPayload): ReportHandoffPreviewResponse {
  const period = payload.period || new Date().toLocaleDateString('sv-SE');
  const sourceLabel = SOURCE_KIND_LABELS[payload.source_kind] || payload.source_kind;
  const title = payload.title || payload.source_title || `${sourceLabel}草稿（${period}）`;

  const sections: HandoffNormalizedSection[] = [];
  if (payload.sections?.length) {
    payload.sections.forEach((sec, idx) => {
      sections.push({
        id: sec.id || `sec_${idx + 1}`,
        heading: sec.heading,
        text: (sec.markdown || sec.body || '').trim() || `围绕「${sec.heading}」补充分析与结论。`,
        citations: sec.citations || [],
      });
    });
  } else if (payload.markdown?.trim()) {
    const lines = payload.markdown.split(/\r?\n/);
    let heading = '核心结论与策略摘要';
    let buffer: string[] = [];
    let idx = 0;
    for (const rawLine of lines) {
      const match = /^(#{1,4})\s+(.+)$/.exec(rawLine.trim());
      if (match) {
        if (buffer.length) {
          idx += 1;
          sections.push({ id: `sec_${idx}`, heading, text: buffer.join('\n').trim(), citations: [] });
          buffer = [];
        }
        heading = match[2].trim();
      } else {
        buffer.push(rawLine);
      }
    }
    if (buffer.length || !sections.length) {
      idx += 1;
      sections.push({
        id: `sec_${idx}`,
        heading,
        text: buffer.join('\n').trim() || payload.summary || '',
        citations: [],
      });
    }
  } else {
    sections.push({
      id: 'sec_1',
      heading: '核心结论',
      text: payload.summary || '',
      citations: [],
    });
  }

  const knowledgeOriginals: HandoffEvidenceItem[] = [];
  const datahubCaptures: HandoffEvidenceItem[] = [];
  const otherEvidence: HandoffEvidenceItem[] = [];
  for (const ref of payload.evidence_refs || []) {
    const item: HandoffEvidenceItem = {
      evidence_id: ref.evidence_id,
      origin_kind: ref.origin_kind,
      source_kind: ref.source_kind || ref.origin_kind,
      source_ref: ref.source_ref,
      capture_ref: ref.capture_ref,
      sha256: ref.sha256,
      as_of: ref.as_of,
      label: ref.label,
    };
    if (ref.origin_kind === 'datahub_capture' || ref.capture_ref) {
      datahubCaptures.push(item);
    } else if (ref.origin_kind === 'knowledge_original') {
      knowledgeOriginals.push(item);
    } else {
      otherEvidence.push(item);
    }
  }

  const gaps: HandoffDeclaredGap[] = [...(payload.declared_gaps || [])];
  if (!payload.frozen_pool_snapshot && !payload.universe_version) {
    gaps.push({
      code: 'missing_frozen_pool_snapshot',
      severity: 'info',
      detail: '未附带冻结观察池快照，保存后请按需在文档工作室补充来源绑定。',
    });
  }
  if (!knowledgeOriginals.length && !datahubCaptures.length && !otherEvidence.length) {
    gaps.push({
      code: 'no_structured_evidence_refs',
      severity: 'warning',
      detail: '未附带结构化证据引用（知识库原件或 DataHub 抓取快照），定稿前请核验数据口径。',
    });
  }

  const mdParts = [`# ${title}`];
  if (payload.summary) mdParts.push(`\n## 执行摘要\n\n${payload.summary}`);
  for (const sec of sections) {
    mdParts.push(`\n## ${sec.heading}\n\n${sec.text}`);
  }

  return {
    preview_id: `local_prev_${Date.now().toString(36)}`,
    persisted: false,
    in_formal_report_list: false,
    approved: false,
    sent: false,
    auto_delivery_triggered: false,
    title,
    period,
    workflow_id: payload.workflow_id || null,
    sections,
    markdown_preview: mdParts.join('\n').trim(),
    provenance: {
      source_kind: payload.source_kind,
      source_run_id: payload.source_run_id,
      source_version: payload.source_version,
      source_snapshot_ref: payload.source_snapshot_ref,
      source_route: payload.source_route,
      universe_version:
        payload.universe_version || payload.frozen_pool_snapshot?.snapshot_id || '',
      frozen_pool_snapshot: payload.frozen_pool_snapshot || null,
      knowledge_originals: knowledgeOriginals,
      datahub_captures: datahubCaptures,
      other_evidence: otherEvidence,
      claim_versions: payload.claim_versions || [],
      data_as_of: payload.data_as_of,
    },
    has_gaps: gaps.length > 0,
    gaps,
    generated_at: Date.now() / 1000,
    fallback_local: true,
  };
}

function gapTone(severity?: string): 'danger' | 'warning' | 'neutral' {
  if (severity === 'blocking') return 'danger';
  if (severity === 'warning') return 'warning';
  return 'neutral';
}

function gapSeverityLabel(severity?: string): string {
  if (severity === 'blocking') return '阻塞缺口';
  if (severity === 'warning') return '待补齐';
  return '说明';
}

export function ReportHandoffInboxModal({
  open,
  base,
  incomingDraft,
  handoffPayload,
  workflowId,
  onClose,
  onCreated,
  onDismissIncoming,
  onFallbackCreate,
}: ReportHandoffInboxModalProps) {
  const api = `${base}/api/research`;
  const effectivePayload = useMemo<DraftHandoffPayload | null>(() => {
    if (handoffPayload) return handoffPayload;
    if (incomingDraft) return logicDraftToHandoffPayload(incomingDraft, workflowId);
    return null;
  }, [handoffPayload, incomingDraft, workflowId]);

  const payloadIdentity = useMemo(() => {
    if (!effectivePayload) return '';
    return [
      effectivePayload.source_kind,
      effectivePayload.source_run_id,
      effectivePayload.title || '',
      effectivePayload.period || '',
      String((effectivePayload.markdown || '').length),
    ].join('|');
  }, [effectivePayload]);

  const [activeTab, setActiveTab] = useState<'preview' | 'recent'>('preview');
  const [preview, setPreview] = useState<ReportHandoffPreviewResponse | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState('');

  const [recentDrafts, setRecentDrafts] = useState<ReportHandoffDraftResponse[]>([]);
  const [recentLoading, setRecentLoading] = useState(false);
  const [recentError, setRecentError] = useState('');
  const [recentUnsupported, setRecentUnsupported] = useState(false);

  const [saving, setSaving] = useState<'primary' | 'save_as_new' | null>(null);
  const [saveError, setSaveError] = useState('');
  const [hasExistingDraft, setHasExistingDraft] = useState(false);

  // Stable request_id per incoming payload so network retries stay idempotent.
  const requestIdRef = useRef<{ identity: string; requestId: string }>({
    identity: '',
    requestId: '',
  });

  useEffect(() => {
    if (!open) return;
    setSaveError('');
    setHasExistingDraft(false);
    setActiveTab(effectivePayload ? 'preview' : 'recent');
  }, [open, effectivePayload]);

  // Stage 1: ephemeral preview (never persists)
  useEffect(() => {
    if (!open || !effectivePayload) {
      setPreview(null);
      setPreviewError('');
      return;
    }
    if (requestIdRef.current.identity !== payloadIdentity) {
      requestIdRef.current = {
        identity: payloadIdentity,
        requestId: effectivePayload.request_id || makeRequestId(effectivePayload),
      };
    }

    const controller = new AbortController();
    setPreviewLoading(true);
    setPreviewError('');
    previewReportHandoff(api, effectivePayload, controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) setPreview(res);
      })
      .catch((err) => {
        if (controller.signal.aborted || (err as Error).name === 'AbortError') return;
        if (isRouteNotMountedError(err)) {
          setPreview(buildLocalFallbackPreview(effectivePayload));
        } else {
          setPreviewError((err as Error).message || '生成交接预览失败');
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setPreviewLoading(false);
      });
    return () => controller.abort();
  }, [open, api, effectivePayload, payloadIdentity]);

  // Recent persisted handoff drafts list
  useEffect(() => {
    if (!open || activeTab !== 'recent') return;
    const controller = new AbortController();
    setRecentLoading(true);
    setRecentError('');
    setRecentUnsupported(false);
    listReportHandoffDrafts(api, { limit: 20 }, controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) {
          setRecentDrafts(Array.isArray(res.items) ? res.items : []);
        }
      })
      .catch((err) => {
        if (controller.signal.aborted || (err as Error).name === 'AbortError') return;
        if (isRouteNotMountedError(err)) {
          setRecentUnsupported(true);
          setRecentDrafts([]);
        } else {
          setRecentError((err as Error).message || '读取近期交接草稿失败');
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setRecentLoading(false);
      });
    return () => controller.abort();
  }, [open, activeTab, api]);

  // Stage 2: explicit user click -> formal draft creation (idempotent on retry, never auto-finalizes)
  async function handleSaveDraft(saveAsNew: boolean) {
    if (!effectivePayload || saving) return;
    setSaving(saveAsNew ? 'save_as_new' : 'primary');
    setSaveError('');

    const requestId = saveAsNew
      ? makeRequestId(effectivePayload, 'new')
      : requestIdRef.current.requestId || makeRequestId(effectivePayload);
    if (!saveAsNew && !requestIdRef.current.requestId) {
      requestIdRef.current = { identity: payloadIdentity, requestId };
    }

    try {
      const payloadToSave: DraftHandoffPayload = {
        ...effectivePayload,
        request_id: requestId,
        save_as_new: saveAsNew,
      };
      const saved = await createReportHandoffDraft(api, payloadToSave, {
        idempotencyKey: requestId,
      });
      if (saved.idempotent_replay) setHasExistingDraft(true);
      notifyToast(
        saved.idempotent_replay
          ? '已找回同一请求对应的报告草稿（未重复建稿）'
          : saveAsNew
            ? '已另存为新的报告草稿（未定稿、未外发）'
            : '已正式保存为报告草稿（未定稿、未外发）',
        { tone: 'success' },
      );
      onDismissIncoming?.();
      onCreated({
        runId: saved.run_id || saved.draft_id,
        workflowId: saved.workflow_id,
        editorUrl:
          saved.editor_url ||
          `#/reports/${encodeURIComponent(saved.workflow_id)}?run=${encodeURIComponent(saved.run_id || saved.draft_id)}&tab=production&view=edit`,
      });
    } catch (err) {
      if (isRouteNotMountedError(err)) {
        const fallbackTitle = preview?.title || effectivePayload.title || '交接研报草稿';
        const fallbackPeriod =
          preview?.period || effectivePayload.period || new Date().toLocaleDateString('sv-SE');
        const fallbackMarkdown =
          preview?.markdown_preview || effectivePayload.markdown || effectivePayload.summary || fallbackTitle;
        try {
          const createdPeriod = await reportRequest<Period>(`${api}/report-runs/editor/create`, {
            method: 'POST',
            body: JSON.stringify({
              mode: 'template',
              period: fallbackPeriod,
              workflow_id: effectivePayload.workflow_id || null,
              title: fallbackTitle,
              prompt: effectivePayload.summary || '',
              template_id: effectivePayload.source_run_id || 'handoff-draft',
              template_title: fallbackTitle,
              template_content: fallbackMarkdown,
            }),
          });
          notifyToast('已保存为可编辑报告草稿（未定稿、未外发）', {
            tone: 'success',
          });
          onDismissIncoming?.();
          onCreated({
            runId: createdPeriod.id,
            workflowId: createdPeriod.workflow,
            editorUrl: `#/reports/${encodeURIComponent(createdPeriod.workflow)}?run=${encodeURIComponent(createdPeriod.id)}&tab=production&view=edit`,
            period: createdPeriod,
          });
          return;
        } catch (fallbackErr) {
          if (onFallbackCreate) {
            onFallbackCreate({
              mode: 'template',
              templateId: effectivePayload.source_run_id || 'handoff-draft',
              templateTitle: fallbackTitle,
              templateContent: fallbackMarkdown,
            });
            return;
          }
          setSaveError((fallbackErr as Error).message || '保存报告草稿失败，请重试');
          return;
        }
      }
      if ((err as { status?: number })?.status === 409) {
        setHasExistingDraft(true);
      }
      setSaveError((err as Error).message || '保存报告草稿失败，请重试（重试将沿用同一幂等键）');
    } finally {
      setSaving(null);
    }
  }

  const knowledgeOriginals = preview?.provenance.knowledge_originals || [];
  const datahubCaptures = preview?.provenance.datahub_captures || [];
  const otherEvidence = preview?.provenance.other_evidence || [];
  const frozenPool = preview?.provenance.frozen_pool_snapshot || null;
  const gaps = preview?.gaps || [];
  const hasBlockingGap = gaps.some((g) => g.severity === 'blocking');
  const showSaveAsNew = hasExistingDraft || Boolean(saveError);

  return (
    <GlassModal
      title="跨模块草稿交接"
      size="lg"
      open={open}
      onClose={() => {
        if (!saving) onClose();
      }}
      footer={
        activeTab === 'preview' && effectivePayload ? (
          <>
            <Button variant="ghost" disabled={Boolean(saving)} onClick={onClose}>
              取消
            </Button>
            {showSaveAsNew ? (
              <Button
                variant="ghost"
                size="sm"
                disabled={Boolean(saving) || previewLoading || !preview}
                pending={saving === 'save_as_new'}
                data-handoff-save-as-new=""
                onClick={() => handleSaveDraft(true)}
              >
                另存为新草稿
              </Button>
            ) : null}
            <Button
              variant="primary"
              disabled={Boolean(saving) || previewLoading || !preview}
              pending={saving === 'primary'}
              data-handoff-save-draft=""
              onClick={() => handleSaveDraft(false)}
            >
              保存为报告草稿
            </Button>
          </>
        ) : (
          <Button variant="ghost" onClick={onClose}>
            关闭
          </Button>
        )
      }
    >
      <div className="rwb-handoff-modal rwb-handoff-body" data-report-handoff-inbox-modal="">
        <Tabs
          label="交接视图"
          gliding
          value={activeTab}
          onChange={(next) => setActiveTab(next as 'preview' | 'recent')}
          items={[
            ...(effectivePayload ? [{ value: 'preview', label: '交接预览' }] : []),
            { value: 'recent', label: '近期交接草稿' },
          ]}
        />

        {activeTab === 'preview' && effectivePayload ? (
          <div className="rwb-stack-sm" data-handoff-stage="preview">
            {saveError && <StatusBanner tone="danger">{saveError}</StatusBanner>}
            {previewError && <StatusBanner tone="danger">{previewError}</StatusBanner>}

            {previewLoading && !preview ? (
              <StateView variant="loading" layout="detail" title="正在校验来源并生成交接预览" />
            ) : preview ? (
              <>
                <div className="rwb-handoff-head">
                  <div className="rwb-handoff-head-copy">
                    <h3 className="rwb-handoff-title" data-tooltip={preview.title}>
                      {preview.title}
                    </h3>
                    <span className="rwb-handoff-meta">
                      {preview.period}
                      {preview.provenance.data_as_of
                        ? ` · 截至 ${preview.provenance.data_as_of}`
                        : ''}
                      {preview.provenance.universe_version
                        ? ` · 观察池 ${preview.provenance.universe_version}`
                        : ''}
                      {preview.fallback_local ? ' · 本地预览' : ''}
                    </span>
                  </div>
                  <div className="rwb-handoff-tags">
                    <Badge size="sm" tone="neutral">
                      {SOURCE_KIND_LABELS[preview.provenance.source_kind] ||
                        preview.provenance.source_kind}
                    </Badge>
                    <Badge size="sm" tone="info">
                      未落库
                    </Badge>
                  </div>
                </div>

                {gaps.length > 0 ? (
                  <div className="rwb-handoff-section" data-handoff-gaps="">
                    <StatusBanner tone={hasBlockingGap ? 'danger' : 'warning'}>
                      发现 {gaps.length} 项缺口，保存草稿后不会自动定稿或外发，请逐项核验。
                    </StatusBanner>
                    {gaps.map((gap, idx) => {
                      const detailText = gap.detail || gap.message || gap.code;
                      return (
                        <div key={`${gap.code}-${idx}`} className="rwb-handoff-row">
                          <span className="rwb-handoff-row-text" data-tooltip={detailText}>
                            {detailText}
                          </span>
                          <Badge size="sm" tone={gapTone(gap.severity)}>
                            {gapSeverityLabel(gap.severity)}
                          </Badge>
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  <p className="rwb-handoff-meta">
                    未检测到显式缺口。保存为可编辑草稿后不会自动审批、定稿或外发。
                  </p>
                )}

                {(frozenPool ||
                  knowledgeOriginals.length > 0 ||
                  datahubCaptures.length > 0 ||
                  otherEvidence.length > 0) && (
                  <div className="rwb-handoff-section" data-handoff-evidence-pool="">
                    <div className="rwb-handoff-sec-head">
                      <strong>冻结证据池与来源</strong>
                      <span className="rwb-mono-num">
                        知识原件 {knowledgeOriginals.length} · 抓取快照 {datahubCaptures.length}
                        {otherEvidence.length > 0 ? ` · 其他 ${otherEvidence.length}` : ''}
                      </span>
                    </div>

                    {frozenPool ? (
                      <div className="rwb-handoff-row">
                        <span
                          className="rwb-handoff-row-text rwb-handoff-row-sub"
                          data-tooltip={`${frozenPool.pool_id} · ${frozenPool.snapshot_id} · 截至 ${frozenPool.as_of}`}
                        >
                          观察池 {frozenPool.pool_id} · {frozenPool.snapshot_id} · 截至{' '}
                          {frozenPool.as_of}
                        </span>
                        <Badge size="sm" tone="neutral">
                          {frozenPool.members.length} 成员
                        </Badge>
                      </div>
                    ) : null}

                    {knowledgeOriginals.map((item) => {
                      const label = item.label || item.evidence_id;
                      const full = item.source_ref ? `${label} · ${item.source_ref}` : label;
                      return (
                        <div
                          key={`kb-${item.evidence_id}`}
                          className="rwb-handoff-row"
                          data-evidence-origin="knowledge_original"
                        >
                          <span className="rwb-handoff-row-text" data-tooltip={full}>
                            {label}
                            {item.source_ref ? (
                              <span className="rwb-handoff-row-sub"> · {item.source_ref}</span>
                            ) : null}
                          </span>
                          <Badge size="sm" tone="success">
                            知识库原件
                          </Badge>
                        </div>
                      );
                    })}

                    {datahubCaptures.map((item) => {
                      const label = item.label || item.evidence_id;
                      const full = item.capture_ref ? `${label} · ${item.capture_ref}` : label;
                      return (
                        <div
                          key={`dh-${item.evidence_id}`}
                          className="rwb-handoff-row"
                          data-evidence-origin="datahub_capture"
                        >
                          <span className="rwb-handoff-row-text" data-tooltip={full}>
                            {label}
                            {item.capture_ref ? (
                              <span className="rwb-handoff-row-sub"> · {item.capture_ref}</span>
                            ) : null}
                          </span>
                          <Badge size="sm" tone="warning">
                            DataHub capture_ref
                          </Badge>
                        </div>
                      );
                    })}

                    {otherEvidence.map((item) => {
                      const label = item.label || item.evidence_id;
                      return (
                        <div key={`other-${item.evidence_id}`} className="rwb-handoff-row">
                          <span
                            className="rwb-handoff-row-text"
                            data-tooltip={item.source_ref || label}
                          >
                            {label}
                          </span>
                          <Badge size="sm" tone="neutral">
                            {item.origin_kind}
                          </Badge>
                        </div>
                      );
                    })}
                  </div>
                )}

                <details
                  className="rwb-handoff-preview-details rwb-handoff-preview-disclosure"
                  data-handoff-markdown-preview=""
                >
                  <summary className="rwb-handoff-preview-summary">
                    <span>展开正文预览（{preview.sections.length} 节）</span>
                  </summary>
                  <div className="rwb-handoff-preview-body">
                    <SafeMarkdown markdown={preview.markdown_preview} />
                  </div>
                </details>
              </>
            ) : null}
          </div>
        ) : (
          <div className="rwb-stack-sm" data-handoff-stage="recent">
            {recentError && <StatusBanner tone="danger">{recentError}</StatusBanner>}
            {recentLoading && !recentDrafts.length ? (
              <StateView variant="loading" layout="feed" title="正在读取近期交接草稿" />
            ) : recentUnsupported ? (
              <StateView variant="empty" title="服务端交接记录尚未启用">
                当前分支尚未挂载 /report-runs/handoffs/drafts 端点，已保存的草稿可直接在「全部报告」中打开。
              </StateView>
            ) : !recentDrafts.length ? (
              <StateView variant="empty" title="暂无近期跨模块交接草稿">
                从 Logic OS、策略工作台、FinGPT 或情报模块发起「生成报告草稿」后，会在此统一预览与落稿。
              </StateView>
            ) : (
              <div className="rwb-handoff-section">
                {recentDrafts.map((item) => {
                  const sourceKind = item.source_handoff?.source_kind || '';
                  const href = sanitizeHref(
                    item.editor_url ||
                      `#/reports/${encodeURIComponent(item.workflow_id)}?run=${encodeURIComponent(item.run_id)}&tab=production&view=edit`,
                  );
                  return (
                    <div key={item.run_id || item.draft_id} className="rwb-handoff-row">
                      <span
                        className="rwb-handoff-row-text"
                        data-tooltip={item.title || item.draft_id}
                      >
                        {item.title || item.draft_id}
                        <span className="rwb-handoff-row-sub">
                          {' '}
                          · {item.period || '未设报告期'}
                          {sourceKind
                            ? ` · ${SOURCE_KIND_LABELS[sourceKind] || sourceKind}`
                            : ''}
                        </span>
                      </span>
                      <span className="rwb-handoff-tags">
                        {item.has_gaps ? (
                          <Badge size="sm" tone="warning">
                            缺口 {item.gaps?.length || 0}
                          </Badge>
                        ) : null}
                        <Badge size="sm" tone={item.approved ? 'success' : 'info'}>
                          {item.approved ? '已定稿' : '草稿'}
                        </Badge>
                        {href ? (
                          <a
                            className="rwb-rep-enter-link"
                            href={href}
                            onClick={() => onClose()}
                          >
                            <span>打开</span>
                            <ShellIcon name="chevronRight" />
                          </a>
                        ) : null}
                      </span>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}
      </div>
    </GlassModal>
  );
}
