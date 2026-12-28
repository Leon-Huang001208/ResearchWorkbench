import React, { useEffect, useRef, useState } from 'react';
import { Button, GlassModal, notifyToast, Select } from './components';
import { FileTypeIcon } from './FileTypeIcon';
import { ShellIcon } from './icons';
import { exportImage, exportName, printReport, reportTitle, type ResearchExport } from './FinGPTExport';
import { wordDocument } from './FinGPTWord';
import type { FinGPTM3Api, LinkageTargetsResponse, SendDeliveryResult } from './fingpt-m2-types';

const LOGIC_DRAFT_HANDOFF_KEY = 'rwb.reports.logic_draft_handoff.v1';
const AUTOMATION_PREFILL_KEY = 'rwb.automation.fingpt_prefill.v1';

function errorText(err: unknown): string {
  return err instanceof Error ? err.message : '操作未完成，请重试。';
}

function errorPayload(err: unknown): Record<string, unknown> | null {
  if (err && typeof err === 'object' && 'payload' in err) {
    const p = (err as { payload?: unknown }).payload;
    if (p && typeof p === 'object') return p as Record<string, unknown>;
  }
  return null;
}

function downloadBlob(blob: Blob, filename: string) {
  const href = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = href;
  a.download = filename;
  a.click();
  window.setTimeout(() => URL.revokeObjectURL(href), 1000);
}

function reportWithSources({ question, markdown, sources }: ResearchExport): string {
  const citations = sources.map((s, i) => {
    const n = /^S[1-9]\d*$/.test(s.id) ? Number(s.id.slice(1)) : i + 1;
    return `[S${n}] ${[s.title, s.provider, s.asof].filter(Boolean).join(' · ')}`;
  });
  return [question, markdown, ...citations].join('\n\n');
}

export interface FinGPTExportModalProps {
  open: boolean;
  report?: ResearchExport;
  turnId?: string;
  sessionId?: string;
  isExternalSession: boolean;
  m3?: FinGPTM3Api;
  onClose: () => void;
  onLog?: (event: string) => void;
}

export function FinGPTExportModal({
  open,
  report,
  turnId,
  sessionId,
  isExternalSession,
  m3,
  onClose,
  onLog,
}: FinGPTExportModalProps) {
  const [busyAction, setBusyAction] = useState('');
  const [error, setError] = useState('');
  const [errorRoute, setErrorRoute] = useState('');
  const [targets, setTargets] = useState<LinkageTargetsResponse | null>(null);
  const [targetsLoading, setTargetsLoading] = useState(false);

  // Expandable compact sub-panels for Delivery & Report Project
  const [activeLinkage, setActiveLinkage] = useState<'' | 'delivery' | 'report'>('');
  const [selectedChannels, setSelectedChannels] = useState<string[]>([]);
  const [deliveryFormat, setDeliveryFormat] = useState<'none' | 'md' | 'docx' | 'pdf' | 'zip'>('pdf');
  const [deliveryResult, setDeliveryResult] = useState<SendDeliveryResult | null>(null);
  const [selectedWorkflowId, setSelectedWorkflowId] = useState('');
  const [attachCharts, setAttachCharts] = useState(true);

  const m3Ref = useRef(m3);
  m3Ref.current = m3;
  const hasM3 = Boolean(m3 && sessionId && isExternalSession);

  useEffect(() => {
    if (!open) return;
    setError('');
    setErrorRoute('');
    setActiveLinkage('');
    setDeliveryResult(null);
    if (!hasM3) return;
    let cancelled = false;
    setTargetsLoading(true);
    void m3Ref.current
      ?.listLinkageTargets()
      .then((res) => {
        if (cancelled) return;
        setTargets(res);
        const firstEnabled = res.deliveryChannels.find((c) => c.enabled);
        if (firstEnabled) setSelectedChannels([firstEnabled.id]);
      })
      .catch(() => {
        if (!cancelled) setTargets(null);
      })
      .finally(() => {
        if (!cancelled) setTargetsLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open, hasM3]);

  if (!report) return null;
  const title = reportTitle(report);
  const baseFilename = exportName(report);

  async function handleExport(format: 'docx' | 'pdf' | 'zip' | 'md' | 'png') {
    if (!report || busyAction) return;
    setBusyAction(format);
    setError('');
    setErrorRoute('');
    try {
      if (format === 'png') {
        downloadBlob(await exportImage(report), `${baseFilename}.png`);
        notifyToast('已导出长图 PNG');
        onClose();
        return;
      }
      if (hasM3 && m3Ref.current) {
        const res = await m3Ref.current.exportSession({
          format,
          scope: 'report',
          turnId,
          title,
          markdown: report.markdown,
          includeCharts: true,
          includeDatahubCsv: true,
        });
        downloadBlob(res.blob, res.filename);
        notifyToast(`已导出 ${res.filename}`);
        onClose();
        return;
      }
      // Graceful fallback for legacy built-in sessions
      if (format === 'pdf') {
        printReport(report);
      } else if (format === 'docx') {
        downloadBlob(wordDocument(report), `${baseFilename}.docx`);
      } else if (format === 'md') {
        downloadBlob(new Blob([reportWithSources(report)], { type: 'text/markdown;charset=utf-8' }), `${baseFilename}.md`);
      } else {
        throw new Error('ZIP 成果包仅支持外置 Harness 会话。');
      }
      onClose();
    } catch (err) {
      onLog?.('report_export_failed');
      setError(errorText(err));
    } finally {
      setBusyAction('');
    }
  }

  async function handleSaveKnowledge() {
    if (!report || !m3Ref.current || busyAction) return;
    setBusyAction('knowledge');
    setError('');
    setErrorRoute('');
    try {
      await m3Ref.current.saveToKnowledge({
        scope: 'report',
        turnId,
        kbId: targets?.knowledge?.kbId || undefined,
        title,
        markdown: report.markdown,
      });
      notifyToast('已保存研究报告到知识库');
      onClose();
    } catch (err) {
      const payload = errorPayload(err);
      setError(errorText(err));
      if (payload?.settings_route && typeof payload.settings_route === 'string') {
        setErrorRoute(payload.settings_route);
      }
    } finally {
      setBusyAction('');
    }
  }

  async function handleSendDelivery() {
    if (!report || !m3Ref.current || busyAction || !selectedChannels.length) return;
    setBusyAction('delivery');
    setError('');
    setErrorRoute('');
    setDeliveryResult(null);
    try {
      const res = await m3Ref.current.sendToDelivery({
        channelIds: selectedChannels,
        turnId,
        title,
        summary: report.markdown.slice(0, 600),
        attachmentFormat: deliveryFormat,
      });
      setDeliveryResult(res);
      const okCount = res.results.filter((r) => r.status === 'sent' || r.status === 'ok' || r.status === 'succeeded').length;
      if (res.ok) {
        notifyToast(`已送达 ${okCount || selectedChannels.length} 个交付渠道`);
      } else {
        setError('部分或全部交付渠道发送失败，请检查渠道配置。');
      }
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusyAction('');
    }
  }

  async function handleHandoffReport() {
    if (!report || !m3Ref.current || busyAction) return;
    setBusyAction('report');
    setError('');
    setErrorRoute('');
    try {
      const res = await m3Ref.current.handoffToReportProject({
        workflowId: selectedWorkflowId || undefined,
        turnId,
        title,
        markdown: report.markdown,
        attachWorkspaceCharts: attachCharts,
      });
      const mode = String(res.mode || 'draft');
      const targetRoute = String(res.target_route || '#/reports?from=fingpt');
      if (mode === 'draft') {
        const draftPayload = (res.draft_handoff && typeof res.draft_handoff === 'object')
          ? res.draft_handoff
          : {
              source: 'fingpt_harness',
              title,
              markdown: report.markdown,
              generated_at: new Date().toISOString(),
            };
        const storageKey = String(res.storage_key || LOGIC_DRAFT_HANDOFF_KEY);
        try {
          window.sessionStorage?.setItem(storageKey, JSON.stringify(draftPayload));
        } catch {
          /* ignore storage quota errors */
        }
        notifyToast('已生成报告草稿，正在前往报告项目');
      } else {
        notifyToast('已关联研究产物到目标报告项目');
      }
      onClose();
      if (typeof window !== 'undefined' && targetRoute) {
        window.location.hash = targetRoute;
      }
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusyAction('');
    }
  }

  async function handleAutomationPrefill() {
    if (!report || !m3Ref.current || busyAction) return;
    setBusyAction('automation');
    setError('');
    setErrorRoute('');
    try {
      const res = await m3Ref.current.getAutomationPrefill({
        turnId,
        title,
        prompt: report.question,
        scheduleKind: 'weekly',
      });
      const storageKey = String(res.storage_key || AUTOMATION_PREFILL_KEY);
      const targetRoute = String(res.target_route || '#/automations?from=fingpt');
      try {
        window.sessionStorage?.setItem(storageKey, JSON.stringify(res));
      } catch {
        /* ignore storage errors */
      }
      notifyToast('已带入定期跟踪预填参数，请确认后手动保存');
      onClose();
      if (typeof window !== 'undefined' && targetRoute) {
        window.location.hash = targetRoute;
      }
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusyAction('');
    }
  }

  function toggleChannel(channelId: string) {
    setSelectedChannels((prev) =>
      prev.includes(channelId) ? prev.filter((id) => id !== channelId) : [...prev, channelId],
    );
  }

  const enabledChannels = (targets?.deliveryChannels || []).filter((c) => c.enabled);
  const sourceCount = report?.sources?.length || 0;

  return (
    <GlassModal
      open={open}
      size="md"
      className="fg-export-modal"
      title="导出与沉淀"
      onClose={() => {
        if (!busyAction) onClose();
      }}
    >
      <div className="fg-export-modal-body" data-export-modal="true">
        <div className="fg-export-doc-head">
          <div className="fg-export-doc-title">{title}</div>
          {sourceCount > 0 && (
            <span className="fg-export-doc-meta is-num">引用 {sourceCount} 项来源</span>
          )}
        </div>

        <section className="fg-export-section" aria-label="导出文档">
          <h4>导出文档</h4>
          <div className={`fg-export-grid ${hasM3 ? 'fg-export-grid-3' : 'fg-export-grid-2'}`}>
            <Button
              variant="ghost"
              className="fg-export-item fg-export-item-file"
              data-export-format="docx"
              disabled={Boolean(busyAction)}
              pending={busyAction === 'docx'}
              onClick={() => void handleExport('docx')}
            >
              <span className="fg-export-item-top">
                <FileTypeIcon name="report.docx" size={18} />
                <span className="fg-export-ext">.docx</span>
              </span>
              <span className="fg-export-item-copy">
                <strong>研报 Word</strong>
                <small>{hasM3 ? '封面、三线表与内嵌图表' : 'Word 文档'}</small>
              </span>
            </Button>
            <Button
              variant="ghost"
              className="fg-export-item fg-export-item-file"
              data-export-format="pdf"
              disabled={Boolean(busyAction)}
              pending={busyAction === 'pdf'}
              onClick={() => void handleExport('pdf')}
            >
              <span className="fg-export-item-top">
                <FileTypeIcon name="report.pdf" size={18} />
                <span className="fg-export-ext">.pdf</span>
              </span>
              <span className="fg-export-item-copy">
                <strong>标准 A4 PDF</strong>
                <small>{hasM3 ? '服务端直出排版 PDF' : '浏览器打印预览'}</small>
              </span>
            </Button>
            {hasM3 && (
              <Button
                variant="ghost"
                className="fg-export-item fg-export-item-file"
                data-export-format="zip"
                disabled={Boolean(busyAction)}
                pending={busyAction === 'zip'}
                onClick={() => void handleExport('zip')}
              >
                <span className="fg-export-item-top">
                  <FileTypeIcon name="bundle.zip" size={18} />
                  <span className="fg-export-ext">.zip</span>
                </span>
                <span className="fg-export-item-copy">
                  <strong>ZIP 成果包</strong>
                  <small>报告、图表、底表与来源</small>
                </span>
              </Button>
            )}
          </div>
          <div className="fg-export-grid fg-export-grid-2">
            <Button
              variant="ghost"
              className="fg-export-item"
              data-export-format="md"
              disabled={Boolean(busyAction)}
              pending={busyAction === 'md'}
              onClick={() => void handleExport('md')}
            >
              <FileTypeIcon name="report.md" size={17} />
              <span className="fg-export-item-copy">
                <strong>Markdown</strong>
                <small>带引用编号纯文本（.md）</small>
              </span>
              <ShellIcon name="download" className="ui-icon fg-export-arrow" />
            </Button>
            <Button
              variant="ghost"
              className="fg-export-item"
              data-export-format="png"
              disabled={Boolean(busyAction)}
              pending={busyAction === 'png'}
              onClick={() => void handleExport('png')}
            >
              <FileTypeIcon name="report.png" size={17} />
              <span className="fg-export-item-copy">
                <strong>长图 PNG</strong>
                <small>高清长图，适合移动端分享</small>
              </span>
              <ShellIcon name="download" className="ui-icon fg-export-arrow" />
            </Button>
          </div>
        </section>

        {hasM3 && (
          <section className="fg-export-section" aria-label="跨模块沉淀">
            <h4>跨模块沉淀</h4>
            <div className="fg-export-grid fg-export-grid-2">
              <Button
                variant="ghost"
                className="fg-export-item"
                data-linkage-action="knowledge"
                disabled={Boolean(busyAction)}
                pending={busyAction === 'knowledge'}
                onClick={() => void handleSaveKnowledge()}
              >
                <ShellIcon name="book" />
                <span className="fg-export-item-copy">
                  <strong>保存到知识库</strong>
                  <small>沉淀本轮报告与溯源元数据</small>
                </span>
                <ShellIcon name="arrowRight" className="ui-icon fg-export-arrow" />
              </Button>
              <Button
                variant="ghost"
                className="fg-export-item"
                data-linkage-action="delivery"
                pressed={activeLinkage === 'delivery'}
                disabled={Boolean(busyAction)}
                onClick={() => setActiveLinkage((cur) => (cur === 'delivery' ? '' : 'delivery'))}
              >
                <ShellIcon name="send" />
                <span className="fg-export-item-copy">
                  <strong>送入交付中心</strong>
                  <small>{targetsLoading ? '读取渠道…' : `${enabledChannels.length} 个可用渠道`}</small>
                </span>
                <ShellIcon name={activeLinkage === 'delivery' ? 'chevronDown' : 'chevronRight'} className="ui-icon fg-export-arrow" />
              </Button>
              <Button
                variant="ghost"
                className="fg-export-item"
                data-linkage-action="report"
                pressed={activeLinkage === 'report'}
                disabled={Boolean(busyAction)}
                onClick={() => setActiveLinkage((cur) => (cur === 'report' ? '' : 'report'))}
              >
                <ShellIcon name="layers" />
                <span className="fg-export-item-copy">
                  <strong>关联到报告项目</strong>
                  <small>导入草稿或挂载至已有项目</small>
                </span>
                <ShellIcon name={activeLinkage === 'report' ? 'chevronDown' : 'chevronRight'} className="ui-icon fg-export-arrow" />
              </Button>
              <Button
                variant="ghost"
                className="fg-export-item"
                data-linkage-action="automation"
                disabled={Boolean(busyAction)}
                pending={busyAction === 'automation'}
                onClick={() => void handleAutomationPrefill()}
              >
                <ShellIcon name="calendarClock" />
                <span className="fg-export-item-copy">
                  <strong>转为定期跟踪</strong>
                  <small>生成定时跟踪任务草稿（需确认）</small>
                </span>
                <ShellIcon name="arrowRight" className="ui-icon fg-export-arrow" />
              </Button>
            </div>

            {activeLinkage === 'delivery' && (
              <div className="fg-linkage-subpanel" data-linkage-panel="delivery">
                {enabledChannels.length === 0 ? (
                  <p className="fg-empty-inline">
                    暂无已启用的交付渠道，可前往 <a href="#/automations">交付与定时任务设置</a> 添加。
                  </p>
                ) : (
                  <>
                    <div className="fg-linkage-channels">
                      {enabledChannels.map((ch) => (
                        <label key={ch.id} className="fg-linkage-check">
                          <input
                            type="checkbox"
                            checked={selectedChannels.includes(ch.id)}
                            onChange={() => toggleChannel(ch.id)}
                          />
                          <span>{ch.name}</span>
                          {ch.kind && <small>{ch.kind}</small>}
                        </label>
                      ))}
                    </div>
                    <div className="fg-linkage-row">
                      <Select
                        aria-label="交付附件格式"
                        value={deliveryFormat}
                        onChange={(e) => setDeliveryFormat(e.target.value as 'none' | 'md' | 'docx' | 'pdf' | 'zip')}
                      >
                        <option value="none">仅正文摘要</option>
                        <option value="pdf">附带 PDF 报告</option>
                        <option value="docx">附带 Word 报告</option>
                        <option value="zip">附带 ZIP 成果包</option>
                        <option value="md">附带 Markdown</option>
                      </Select>
                      <Button
                        size="sm"
                        variant="primary"
                        disabled={!selectedChannels.length || Boolean(busyAction)}
                        pending={busyAction === 'delivery'}
                        onClick={() => void handleSendDelivery()}
                      >
                        确认发送
                      </Button>
                    </div>
                  </>
                )}
                {deliveryResult && (
                  <ul className="fg-delivery-results">
                    {deliveryResult.results.map((r) => (
                      <li key={r.channelId}>
                        <span>{r.channelName}</span>
                        <small>{r.status}{r.errorCode ? ` · ${r.errorCode}` : ''}</small>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}

            {activeLinkage === 'report' && (
              <div className="fg-linkage-subpanel" data-linkage-panel="report">
                <label className="fg-manage-field">
                  <span>目标报告项目</span>
                  <Select
                    aria-label="选择目标报告项目"
                    value={selectedWorkflowId}
                    onChange={(e) => setSelectedWorkflowId(e.target.value)}
                  >
                    <option value="">新建报告草稿（跳转报告工作台）</option>
                    {(targets?.reportProjects || []).map((proj) => (
                      <option key={proj.id} value={proj.id}>
                        {proj.title}{proj.status ? ` · ${proj.status}` : ''}
                      </option>
                    ))}
                  </Select>
                </label>
                {selectedWorkflowId && (
                  <label className="fg-linkage-check">
                    <input
                      type="checkbox"
                      checked={attachCharts}
                      onChange={(e) => setAttachCharts(e.target.checked)}
                    />
                    <span>同步挂载本会话工作区图表</span>
                  </label>
                )}
                <div className="fg-linkage-row">
                  <Button
                    size="sm"
                    variant="primary"
                    disabled={Boolean(busyAction)}
                    pending={busyAction === 'report'}
                    onClick={() => void handleHandoffReport()}
                  >
                    {selectedWorkflowId ? '挂载到所选项目' : '生成草稿并前往报告'}
                  </Button>
                </div>
              </div>
            )}
          </section>
        )}

        {error && (
          <div className="fg-error" role="alert">
            <span>{error}</span>
            {errorRoute && (
              <>
                {' '}
                <a href={errorRoute} onClick={onClose}>前往设置</a>
              </>
            )}
          </div>
        )}
      </div>
    </GlassModal>
  );
}
