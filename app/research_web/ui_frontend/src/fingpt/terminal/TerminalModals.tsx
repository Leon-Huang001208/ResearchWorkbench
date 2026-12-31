import React from 'react';
import { Button, GlassModal } from '../../components';
import { FinGPTCrossReviewModal, type FinGPTCrossReviewSubmitPayload } from '../../FinGPTCrossReviewModal';
import { reportTitle, type ResearchExport } from '../../FinGPTExport';
import { FinGPTExportModal } from '../../FinGPTExportModal';
import { FinGPTMaterialModal } from '../../FinGPTMaterialModal';
import { FinGPTFilePreviewModal } from '../../FinGPTResearchPanel';
import { ShellIcon } from '../../icons';
import { sanitizeHref } from '../../workspace-utils';
import type { FinGPTWorkspaceProps } from '../../workspace-types';
import { FinGPTFullscreenReader, FinGPTImageLightbox } from '../FinGPTFullscreenReader';
import type {
  DataResult,
  FullReaderState,
  LightboxImageState,
  Source,
  Study,
  TerminalModel,
  WorkspaceFile,
} from '../fingpt-types';
import type { CrossReviewTargetState } from './terminal-helpers';

export interface TerminalModalsProps {
  t: TerminalModel;
  sessionId?: string;
  historyId?: string;
  m2Enabled: boolean;
  home: boolean;
  enabled: boolean;
  deskOpen: boolean;
  desk: React.ReactNode;
  history: React.ReactNode;
  lightboxImage: LightboxImageState | null;
  onCloseLightbox: () => void;
  prefill: string;
  onClosePrefill: () => void;
  onApplyPrefill: (prompt: string, replace: boolean) => void;
  full?: FullReaderState;
  readerSourcesOpen: boolean;
  readerActiveSource: number | null;
  readerLocateToken: number;
  hasWorkspaceFiles: boolean;
  allAuditFiles: WorkspaceFile[];
  promoteButton?: React.ReactNode;
  resolveAnswerSources: (roundSources?: Source[]) => Source[];
  onToggleReaderSources: () => void;
  onCloseReaderSources: () => void;
  onOpenReaderSource: (n: number) => void;
  onOpenExport: (report: ResearchExport, turnId?: string) => void;
  onOpenAuditFile: (file: WorkspaceFile) => void;
  onCloseFullReader: () => void;
  downloadReport?: ResearchExport;
  downloadTurnId?: string;
  saving: string;
  exportError: string;
  onCloseExport: () => void;
  onSaveReport: (format: string) => void;
  crossReviewTarget: CrossReviewTargetState | null;
  providers: NonNullable<FinGPTWorkspaceProps['harnessPickerData']>['providers'];
  crossReviewing: boolean;
  crossReviewError: string;
  onCloseCrossReview: () => void;
  onSubmitCrossReview: (payload: FinGPTCrossReviewSubmitPayload) => Promise<void>;
  auditPreviewFile: WorkspaceFile | null;
  onCloseAuditPreview: () => void;
  onOpenAuditInPanel: (file: WorkspaceFile) => void;
  materialModalOpen: boolean;
  onCloseMaterialModal: () => void;
  onMaterialsAdded: () => void;
  side: boolean;
  onCloseSide: () => void;
  panel: string;
  problem: string;
  loading: boolean;
  selected?: Study;
  title: string;
  onTitleChange: (next: string) => void;
  output?: DataResult;
  onDismissPanel: () => void;
  onOpenPanel: (name: string) => void;
  run: (action: () => void | Promise<void>) => Promise<void>;
}

export function TerminalModals({
  t,
  sessionId,
  historyId,
  m2Enabled,
  enabled,
  deskOpen,
  desk,
  history,
  lightboxImage,
  onCloseLightbox,
  prefill,
  onClosePrefill,
  onApplyPrefill,
  full,
  readerSourcesOpen,
  readerActiveSource,
  readerLocateToken,
  hasWorkspaceFiles,
  allAuditFiles,
  promoteButton,
  resolveAnswerSources,
  onToggleReaderSources,
  onCloseReaderSources,
  onOpenReaderSource,
  onOpenExport,
  onOpenAuditFile,
  onCloseFullReader,
  downloadReport,
  downloadTurnId,
  saving,
  exportError,
  onCloseExport,
  onSaveReport,
  crossReviewTarget,
  providers,
  crossReviewing,
  crossReviewError,
  onCloseCrossReview,
  onSubmitCrossReview,
  auditPreviewFile,
  onCloseAuditPreview,
  onOpenAuditInPanel,
  materialModalOpen,
  onCloseMaterialModal,
  onMaterialsAdded,
  side,
  onCloseSide,
  panel,
  problem,
  loading,
  selected,
  title,
  onTitleChange,
  output,
  onDismissPanel,
  onOpenPanel,
  run,
}: TerminalModalsProps) {
  const message = <div role="alert" className="fg-error">{problem}</div>;
  return (
    <>
      <FinGPTImageLightbox image={lightboxImage} onClose={onCloseLightbox} />
      <GlassModal open={!!prefill && !sessionId} size="sm" title="替换当前草稿？" onClose={onClosePrefill}>
        <div className="fg-dialog">
          <p>替换将清除原问题和研究配置，解除附件关联。原文件仍会保留，新问题不会自动发送。</p>
          <p>{prefill.slice(0, 160)}{prefill.length > 160 ? '…' : ''}</p>
          <div className="fg-row">
            <Button onClick={onClosePrefill}>保留草稿</Button>
            <Button variant="danger" disabled={!enabled} onClick={() => onApplyPrefill(prefill, true)}>替换草稿</Button>
          </div>
        </div>
      </GlassModal>
      <FinGPTFullscreenReader
        full={full}
        sourcesOpen={readerSourcesOpen}
        activeSource={readerActiveSource}
        locateToken={readerLocateToken}
        hasWorkspaceFiles={hasWorkspaceFiles}
        sessionId={sessionId}
        historyId={historyId}
        allAuditFiles={allAuditFiles}
        m2={t.m2}
        m2Enabled={m2Enabled}
        queryRows={t.queryRows}
        resolveAnswerSources={resolveAnswerSources}
        promoteButton={promoteButton}
        onToggleSources={onToggleReaderSources}
        onCloseSources={onCloseReaderSources}
        onOpenSource={onOpenReaderSource}
        onOpenExport={(report) => onOpenExport(report)}
        onOpenAuditFile={onOpenAuditFile}
        onClose={onCloseFullReader}
      />
      {m2Enabled && t.m3 && sessionId ? (
        <FinGPTExportModal
          open={Boolean(downloadReport)}
          report={downloadReport}
          turnId={downloadTurnId}
          sessionId={sessionId}
          isExternalSession={t.sessionFamily === 'external_harness'}
          m3={t.m3}
          onClose={onCloseExport}
          onLog={t.log}
        />
      ) : (
        <GlassModal open={!!downloadReport} size="sm" title="导出报告" onClose={() => { if (!saving) onCloseExport(); }}>
          {downloadReport && (
            <div className="fg-dialog fg-export-options">
              <strong>{reportTitle(downloadReport)}</strong>
              {Object.entries({ docx: 'Word 文档', pdf: '打印 / PDF', png: '长图 PNG', md: 'Markdown' }).map(([format, name]) => (
                <Button key={format} variant="ghost" disabled={!!saving} pending={saving === format} onClick={() => onSaveReport(format)}>
                  <ShellIcon name={saving === format ? 'spinner' : 'download'} />{saving === format ? '导出中…' : name}
                </Button>
              ))}
              {exportError && <p className="fg-error" role="alert">{exportError}</p>}
            </div>
          )}
        </GlassModal>
      )}
      <FinGPTCrossReviewModal
        open={Boolean(crossReviewTarget)}
        targetTurnId={crossReviewTarget?.turnId}
        targetHarnessId={crossReviewTarget?.harnessId}
        targetHarnessName={crossReviewTarget?.harnessName}
        targetModel={crossReviewTarget?.model}
        providers={providers}
        busy={crossReviewing}
        error={crossReviewError}
        onClose={onCloseCrossReview}
        onSubmit={onSubmitCrossReview}
      />
      <FinGPTFilePreviewModal
        file={auditPreviewFile}
        sessionId={sessionId}
        m2={t.m2}
        onClose={onCloseAuditPreview}
        onOpenInPanel={onOpenAuditInPanel}
      />
      <FinGPTMaterialModal
        open={materialModalOpen}
        onClose={onCloseMaterialModal}
        m2={t.m2}
        onUploadFallback={(files) => t.upload(files)}
        onMaterialsAdded={onMaterialsAdded}
      />
      <GlassModal open={side} title="研究任务" drawer onClose={onCloseSide}>{side && history}</GlassModal>
      <GlassModal
        open={Boolean(panel)}
        size="lg"
        drawer={panel === 'detail'}
        onClose={onDismissPanel}
        title={({ manage: '管理研究', trash: '删除研究', detail: '研究详情', lookup: 'DataHub 检索' } as Record<string, string>)[panel] || 'FinGPT'}
      >
        <div className="fg-dialog">
          {problem && message}
          {loading && <p role="status">正在读取 DataHub…</p>}
          {selected && panel === 'manage' && (
            <>
              <input className="rwb-input" aria-label="研究标题" value={title} onChange={(e) => onTitleChange(e.target.value)} maxLength={80} />
              <div className="fg-row">
                <Button variant="primary" disabled={!title.trim()} onClick={() => void run(async () => { await t.rename(selected.id, title.trim()); onDismissPanel(); })}>重命名</Button>
                <Button disabled={selected.running} variant="danger" onClick={() => onOpenPanel('trash')}>删除</Button>
              </div>
            </>
          )}
          {selected && panel === 'trash' && (
            <>
              <p>将「{selected.title}」移到回收站？</p>
              <div className="fg-row">
                <Button onClick={onDismissPanel}>取消</Button>
                <Button variant="danger" onClick={() => void run(async () => { await t.trash(selected.id); onDismissPanel(); })}>删除</Button>
              </div>
            </>
          )}
          {panel === 'detail' && !deskOpen && desk}
          {panel === 'lookup' && output && (
            <>
              <strong>{output.tool_name} · {output.provider || output.source}</strong>
              <small>{output.as_of || output.retrieved_at}</small>
              {output.rows.map((r, i) => <pre key={i}>{JSON.stringify(r, null, 2)}</pre>)}
              {output.limitations?.map((v, i) => <small key={i}>{v}</small>)}
              {output.export_url && <a href={sanitizeHref(output.export_url)} download>下载 CSV</a>}
            </>
          )}
        </div>
      </GlassModal>
    </>
  );
}
