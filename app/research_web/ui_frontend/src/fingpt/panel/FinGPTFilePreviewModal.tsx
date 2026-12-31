import React, { useEffect, useRef, useState } from 'react';
import { Button, GlassModal, notifyToast } from '../../components';
import { ShellIcon } from '../../icons';
import { FileTypeIcon } from '../../FileTypeIcon';
import { SafeMarkdown, sanitizeHref } from '../../workspace-utils';
import { resolveFinGPTWorkspaceHref } from '../../fingpt-ticker-links';
import { FinGPTInteractiveChart, parseInteractiveChartSpec } from '../../FinGPTInteractiveChart';
import { FinGPTSpreadsheetViewer } from '../../FinGPTSpreadsheetViewer';
import { FinGPTCodeViewer } from '../../FinGPTCodeViewer';
import type { FilePreviewResponse, FinGPTM2Api, WorkspaceFileItem } from '../../fingpt-m2-types';
import { errorText, formatFileSize } from './source-formatters';
import { resolveWorkspaceFilePreview } from './workspace-files';

export function FinGPTFilePreviewModal({
  file,
  sessionId,
  m2,
  onClose,
  onOpenInPanel,
}: {
  file: WorkspaceFileItem | null;
  sessionId?: string;
  m2?: FinGPTM2Api;
  onClose: () => void;
  onOpenInPanel?: (file: WorkspaceFileItem) => void;
}) {
  const [previewData, setPreviewData] = useState<FilePreviewResponse | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState('');
  const m2Ref = useRef(m2);
  m2Ref.current = m2;
  const reqIdRef = useRef(0);

  async function loadPreview(target: WorkspaceFileItem, sheet = '') {
    const reqId = ++reqIdRef.current;
    setPreviewLoading(true);
    setPreviewError('');
    try {
      const data = await resolveWorkspaceFilePreview(target, {
        m2: m2Ref.current,
        sessionId,
        sheet,
        preferDirectImage: false,
        parseTables: true,
      });
      if (reqId !== reqIdRef.current) return;
      setPreviewData(data);
    } catch (err) {
      if (reqId !== reqIdRef.current) return;
      setPreviewError(errorText(err));
      setPreviewData(null);
    } finally {
      if (reqId === reqIdRef.current) setPreviewLoading(false);
    }
  }

  useEffect(() => {
    if (!file) {
      reqIdRef.current += 1;
      setPreviewData(null);
      setPreviewError('');
      setPreviewLoading(false);
      return;
    }
    void loadPreview(file);
  }, [file, sessionId]);

  const pathSegments = (file?.path || '').split('/').filter(Boolean);

  return (
    <GlassModal
      open={Boolean(file)}
      size="xl"
      className="fg-file-preview-modal"
      title={
        file ? (
          <span className="fg-file-preview-title">
            <FileTypeIcon name={file.name} size={15} />
            <span>{file.name}</span>
          </span>
        ) : '文件预览'
      }
      headerActions={
        file && onOpenInPanel ? (
          <Button
            variant="ghost"
            size="sm"
            className="fg-preview-dock-btn"
            data-preview-open-in-panel="true"
            onClick={() => onOpenInPanel(file)}
          >
            <ShellIcon name="panelRight" />
            <span>在面板中打开</span>
          </Button>
        ) : undefined
      }
      onClose={onClose}
    >
      {file && (
        <div className="fg-file-preview-dialog" data-file-preview-modal="true" data-preview-file-path={file.path}>
          <div className="fg-file-preview-bar">
            <div className="fg-file-preview-meta">
              <span className="fg-file-preview-crumb">
                {pathSegments.map((seg, idx) => (
                  <React.Fragment key={`${seg}-${idx}`}>
                    {idx > 0 && <span className="fg-file-preview-crumb-sep" aria-hidden="true">›</span>}
                    <span className={idx === pathSegments.length - 1 ? 'is-current' : ''}>{seg}</span>
                  </React.Fragment>
                ))}
              </span>
              {formatFileSize(previewData?.sizeBytes ?? file.sizeBytes) && (
                <small className="is-num">{formatFileSize(previewData?.sizeBytes ?? file.sizeBytes)}</small>
              )}
              {previewData?.kind === 'table' && previewData.totalRows !== undefined && (
                <small className="is-num">
                  共 {previewData.totalRows} 行{previewData.truncated ? '（预览前 200 行）' : ''}
                </small>
              )}
            </div>
            <div className="fg-file-preview-actions">
              {previewData?.text && (
                <Button
                  size="sm"
                  variant="ghost"
                  aria-label="复制文件内容"
                  data-tooltip="复制文件内容"
                  onClick={() => {
                    void navigator.clipboard?.writeText(previewData.text || '').then(() => notifyToast('已复制文件内容'));
                  }}
                >
                  <ShellIcon name="copy" />
                </Button>
              )}
              {(previewData?.downloadUrl || file.downloadUrl || file.previewUrl) && (
                <a
                  className="rwb-button"
                  data-variant="ghost"
                  data-size="sm"
                  aria-label="下载原文件"
                  data-tooltip="下载原文件"
                  href={sanitizeHref(previewData?.downloadUrl || file.downloadUrl || file.previewUrl)}
                  download={file.name}
                >
                  <ShellIcon name="download" />
                </a>
              )}
            </div>
          </div>

          {previewLoading && <p className="fg-empty" role="status">正在加载文件预览…</p>}
          {previewError && <p role="alert" className="fg-error">{previewError}</p>}

          {!previewLoading && previewData && (
            <div className="fg-file-preview-stage" data-preview-kind={previewData.kind}>
              {previewData.kind === 'chart' && (previewData.chartSpec || parseInteractiveChartSpec(previewData.text)) && (
                <FinGPTInteractiveChart spec={(previewData.chartSpec || parseInteractiveChartSpec(previewData.text))!} />
              )}

              {previewData.kind === 'image' && (
                <img src={sanitizeHref(previewData.previewUrl)} alt={previewData.name} />
              )}

              {previewData.kind === 'table' && (
                <FinGPTSpreadsheetViewer
                  preview={previewData}
                  loadingSheet={previewLoading}
                  showDownload={false}
                  onSelectSheet={(sheet) => void loadPreview(file, sheet)}
                />
              )}

              {previewData.kind === 'text' && (
                <div className="fg-preview-text-stage">
                  {previewData.truncated && (
                    <div className="fg-preview-truncated" role="status">文件较大，已截断展示，可下载原文件查看完整内容。</div>
                  )}
                  {/\.md$/i.test(previewData.name) ? (
                    <div className="fg-body">
                      <SafeMarkdown
                        content={previewData.text || ''}
                        resolveHref={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
                        resolveImageSrc={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
                      />
                    </div>
                  ) : (
                    <FinGPTCodeViewer code={previewData.text || ''} filename={previewData.name} />
                  )}
                </div>
              )}

              {previewData.kind === 'pdf' && (
                <iframe
                  className="fg-preview-pdf"
                  title={previewData.name}
                  src={sanitizeHref(previewData.previewUrl)}
                />
              )}

              {previewData.kind === 'binary' && (
                <div className="fg-preview-binary">
                  <ShellIcon name="document" />
                  <p>当前文件类型暂不支持在线预览，请下载到本地打开。</p>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </GlassModal>
  );
}

export function PanelFullscreenPreviewModal({
  previewTarget,
  previewData,
  previewLoading,
  previewError,
  sessionId,
  onClose,
  onSelectSheet,
}: {
  previewTarget: WorkspaceFileItem | null;
  previewData: FilePreviewResponse | null;
  previewLoading: boolean;
  previewError: string;
  sessionId?: string;
  onClose: () => void;
  onSelectSheet: (file: WorkspaceFileItem, sheet: string) => void;
}) {
  return (
    <GlassModal
      open={Boolean(previewTarget)}
      size="xl"
      className="fg-file-preview-modal"
      title={previewTarget?.name || '文件预览'}
      onClose={onClose}
    >
      {previewTarget && (
        <div className="fg-file-preview-dialog">
          <div className="fg-file-preview-bar">
            <div className="fg-file-preview-meta">
              <span>{previewTarget.path}</span>
              {formatFileSize(previewData?.sizeBytes ?? previewTarget.sizeBytes) && (
                <small className="is-num">{formatFileSize(previewData?.sizeBytes ?? previewTarget.sizeBytes)}</small>
              )}
              {previewData?.kind === 'table' && previewData.totalRows !== undefined && (
                <small className="is-num">
                  共 {previewData.totalRows} 行{previewData.truncated ? '（预览前 200 行）' : ''}
                </small>
              )}
            </div>
            <div className="fg-file-preview-actions">
              {previewData?.text && (
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => {
                    void navigator.clipboard?.writeText(previewData.text || '').then(() => notifyToast('已复制文件内容'));
                  }}
                >
                  <ShellIcon name="copy" />
                  复制
                </Button>
              )}
              {(previewData?.downloadUrl || previewTarget.downloadUrl || previewTarget.previewUrl) && (
                <a
                  className="rwb-button"
                  data-variant="primary"
                  data-size="sm"
                  href={sanitizeHref(previewData?.downloadUrl || previewTarget.downloadUrl || previewTarget.previewUrl)}
                  download={previewTarget.name}
                >
                  <ShellIcon name="download" />
                  下载原文件
                </a>
              )}
            </div>
          </div>

          {previewLoading && <p className="fg-empty" role="status">正在加载文件预览…</p>}
          {previewError && <p role="alert" className="fg-error">{previewError}</p>}

          {!previewLoading && previewData && (
            <div className="fg-file-preview-stage" data-preview-kind={previewData.kind}>
              {previewData.kind === 'chart' && (previewData.chartSpec || parseInteractiveChartSpec(previewData.text)) && (
                <FinGPTInteractiveChart spec={(previewData.chartSpec || parseInteractiveChartSpec(previewData.text))!} />
              )}

              {previewData.kind === 'image' && (
                <img src={sanitizeHref(previewData.previewUrl)} alt={previewData.name} />
              )}

              {previewData.kind === 'table' && (
                <FinGPTSpreadsheetViewer
                  preview={previewData}
                  loadingSheet={previewLoading}
                  showDownload={false}
                  onSelectSheet={(sheet) => onSelectSheet(previewTarget, sheet)}
                />
              )}

              {previewData.kind === 'text' && (
                <div className="fg-preview-text-stage">
                  {previewData.truncated && (
                    <div className="fg-preview-truncated" role="status">文件较大，已截断展示，可下载原文件查看完整内容。</div>
                  )}
                  {/\.md$/i.test(previewData.name) ? (
                    <div className="fg-body">
                      <SafeMarkdown
                        content={previewData.text || ''}
                        resolveHref={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
                        resolveImageSrc={(raw) => resolveFinGPTWorkspaceHref(raw, sessionId)}
                      />
                    </div>
                  ) : (
                    <FinGPTCodeViewer code={previewData.text || ''} filename={previewData.name} />
                  )}
                </div>
              )}

              {previewData.kind === 'pdf' && (
                <iframe
                  className="fg-preview-pdf"
                  title={previewData.name}
                  src={sanitizeHref(previewData.previewUrl)}
                />
              )}

              {previewData.kind === 'binary' && (
                <div className="fg-preview-binary">
                  <ShellIcon name="document" />
                  <p>当前文件类型暂不支持在线预览，请下载到本地打开。</p>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </GlassModal>
  );
}
