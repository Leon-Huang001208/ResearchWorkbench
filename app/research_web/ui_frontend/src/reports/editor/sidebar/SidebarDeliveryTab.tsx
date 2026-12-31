import React from 'react';
import { Select } from '../../../components';
import { FileTypeIcon } from '../../../FileTypeIcon';
import { ShellIcon } from '../../../icons';
import { ReportOfficeSync } from '../../../ReportOfficeSync';
import type { Period, Revision } from '../../../report-editor-api';
import { REVISION_ORIGINS, sanitizeHref } from './sidebarHelpers';

export interface SidebarDeliveryTabProps {
  base: string;
  filename: string;
  fileUrl: string;
  artifacts: string[];
  filenames: string[];
  versions: Record<string, Revision[]>;
  history: Revision[];
  books: string[];
  workbook: string;
  locked: boolean;
  frozen: boolean;
  dirtyCount: number;
  onSelectWorkbook: (name: string) => void;
  onRefreshChartsFromWorkbook: () => void;
  onOfficeSyncBusy: (busy: boolean) => void;
  onOfficeSyncPending: (pending: boolean) => void;
  onOfficeSynced: (updated: Period) => Promise<void>;
  onModernExport?: (format: 'pdf' | 'docx') => void;
  exportingFormat?: 'pdf' | 'docx' | null;
  moreOptionsContent: React.ReactNode;
}

export function SidebarDeliveryTab({
  base,
  filename,
  fileUrl,
  artifacts,
  filenames,
  versions,
  history,
  books,
  workbook,
  locked,
  frozen,
  dirtyCount,
  onSelectWorkbook,
  onRefreshChartsFromWorkbook,
  onOfficeSyncBusy,
  onOfficeSyncPending,
  onOfficeSynced,
  onModernExport,
  exportingFormat,
  moreOptionsContent,
}: SidebarDeliveryTabProps) {
  const isSupportingWorkbook = (name: string) => /\.(xlsx|xls|xlsm|csv|tsv)$/i.test(name);
  const downloadableFiles = Array.from(new Set([...filenames, ...artifacts])).map((name) => {
    const isArtifact = artifacts.includes(name);
    const fileHistory = versions[name] || [];
    const latestSha = fileHistory.at(-1)?.sha;
    const href = isArtifact
      ? `${base}/artifacts/${encodeURIComponent(name)}?download=1`
      : latestSha
        ? `${base}/editor/${encodeURIComponent(name)}/versions/${encodeURIComponent(latestSha)}`
        : `${base}/artifacts/${encodeURIComponent(name)}?download=1`;
    const ext = name.split('.').pop()?.toLowerCase() || '';
    const kindLabel =
      ext === 'docx' || ext === 'doc'
        ? 'Word 成稿'
        : ext === 'pdf'
          ? 'PDF 成稿'
          : ext === 'pptx' || ext === 'ppt'
            ? '演示文稿'
            : '主成稿';
    const versionCount = fileHistory.length || (name === filename ? history.length : 0);
    return { name, href, kindLabel, versionCount };
  });
  const nonSheetFiles = downloadableFiles.filter(({ name }) => !isSupportingWorkbook(name));
  const primaryFiles = nonSheetFiles.length > 0 ? nonSheetFiles : downloadableFiles;
  const supportingFiles =
    nonSheetFiles.length > 0
      ? downloadableFiles.filter(({ name }) => isSupportingWorkbook(name))
      : [];

  return (
    <div className="rwb-claude-body" data-delivery-pane="">
      <div className="rwb-claude-scroll-pane rwb-stack-md">
        <section className="rwb-review-checklist-block rwb-stack-sm" data-delivery-primary="">
          <h3 className="rwb-review-kicker">成稿交付</h3>
          {primaryFiles.length === 0 ? (
            <p className="rwb-muted-sm">暂无成稿</p>
          ) : (
            <div className="rwb-delivery-primary-list">
              {primaryFiles.map(({ name, href, kindLabel, versionCount }) => (
                <a
                  key={name}
                  className="rwb-delivery-primary-row"
                  href={sanitizeHref(href)}
                  download={name}
                >
                  <span className="rwb-delivery-primary-main">
                    <FileTypeIcon name={name} size={16} />
                    <span className="rwb-delivery-primary-meta">
                      <span className="rwb-delivery-primary-title rwb-ellipsis">{name}</span>
                      <span className="rwb-delivery-primary-sub">
                        {kindLabel}
                        {versionCount > 0 ? ` · v${versionCount}` : ''}
                      </span>
                    </span>
                  </span>
                  <span className="rwb-delivery-primary-action" aria-hidden="true">
                    <ShellIcon name="download" />
                  </span>
                </a>
              ))}
            </div>
          )}

          {onModernExport && (
            <div className="rwb-delivery-quick-exports" data-delivery-quick-exports="">
              <button
                type="button"
                className="rwb-delivery-export-btn"
                disabled={Boolean(exportingFormat)}
                onClick={() => onModernExport('pdf')}
              >
                <ShellIcon name="filePdf" />
                <span>{exportingFormat === 'pdf' ? '导出中…' : '导出 PDF'}</span>
              </button>
              <button
                type="button"
                className="rwb-delivery-export-btn"
                disabled={Boolean(exportingFormat)}
                onClick={() => onModernExport('docx')}
              >
                <ShellIcon name="fileDocx" />
                <span>{exportingFormat === 'docx' ? '导出中…' : '导出 Word'}</span>
              </button>
            </div>
          )}
        </section>

        {history.length > 0 && (
          <section className="rwb-review-checklist-block rwb-stack-xs">
            <h3 className="rwb-review-kicker">版本记录（{history.length}）</h3>
            <div className="rwb-delivery-version-list">
              {[...history]
                .reverse()
                .slice(0, 6)
                .map((rev, idx) => (
                  <div key={rev.sha} className="rwb-delivery-version-row">
                    <span className="rwb-delivery-ver-left">
                      <span className="rwb-delivery-ver-tag rwb-mono-num">
                        v{history.length - idx}
                      </span>
                      <span>{REVISION_ORIGINS[rev.origin] || rev.origin}</span>
                    </span>
                    <small className={idx === 0 ? 'rwb-delivery-ver-cur' : 'rwb-muted-sm'}>
                      {idx === 0 ? '当前' : '历史'}
                    </small>
                  </div>
                ))}
            </div>
          </section>
        )}

        <details className="rwb-re-collapse">
          <summary>
            <span>更多选项</span>
            <ShellIcon name="chevronDown" />
          </summary>
          <div className="rwb-re-meta-body rwb-stack-md">
            {supportingFiles.length > 0 && (
              <section className="rwb-stack-xs" data-delivery-supporting="">
                <h3 className="rwb-review-kicker">配套底稿下载（{supportingFiles.length}）</h3>
                <div className="rwb-delivery-file-list">
                  {supportingFiles.map(({ name, href }) => (
                    <a
                      key={name}
                      className="rwb-delivery-file-row"
                      href={sanitizeHref(href)}
                      download={name}
                    >
                      <span className="rwb-delivery-file-name">
                        <FileTypeIcon name={name} size={14} />
                        <span className="rwb-ellipsis">{name}</span>
                      </span>
                      <ShellIcon name="download" />
                    </a>
                  ))}
                </div>
              </section>
            )}
            {fileUrl && history.length > 0 && (
              <ReportOfficeSync
                url={fileUrl}
                filename={filename}
                revisions={history}
                disabled={frozen || Boolean(dirtyCount)}
                saved={onOfficeSynced}
                onBusy={onOfficeSyncBusy}
                onPending={onOfficeSyncPending}
              />
            )}
            {books.length > 0 && !locked && (
              <section className="rwb-stack-xs">
                <h3 className="rwb-review-kicker">指定底稿同步图表</h3>
                <div className="rwb-delivery-sync-row">
                  <Select value={workbook} onChange={(e) => onSelectWorkbook(e.target.value)}>
                    {books.map((name) => (
                      <option key={name} value={name}>
                        {name}
                      </option>
                    ))}
                  </Select>
                  <button
                    type="button"
                    className="rwb-claude-status-btn is-primary"
                    disabled={frozen}
                    onClick={onRefreshChartsFromWorkbook}
                  >
                    更新图表
                  </button>
                </div>
              </section>
            )}
            {moreOptionsContent}
          </div>
        </details>
      </div>
    </div>
  );
}
