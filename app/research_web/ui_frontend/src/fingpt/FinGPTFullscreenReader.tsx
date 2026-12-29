import React from 'react';
import { createPortal } from 'react-dom';
import { Button, GlassModal, notifyToast } from '../components';
import type { ResearchExport } from '../FinGPTExport';
import { FinGPTReaderSourcesPanel } from '../FinGPTReaderSourcesPanel';
import { ShellIcon } from '../icons';
import type { FinGPTM2Api } from '../fingpt-m2-types';
import { safeImagePreviewSrc, splitSources } from './fingpt-helpers';
import { FinGPTMarkdown } from './FinGPTMarkdown';
import type { FullReaderState, LightboxImageState, Source, TerminalModel, WorkspaceFile } from './fingpt-types';

export function FinGPTImageLightbox({
  image,
  onClose,
}: {
  image: LightboxImageState | null;
  onClose: () => void;
}) {
  if (!image || typeof document === 'undefined') return null;
  return createPortal(
    <div
      className="fg-image-lightbox"
      role="dialog"
      aria-modal="true"
      aria-label={image.name}
      data-image-lightbox="true"
      onClick={(ev) => {
        if (ev.target === ev.currentTarget) onClose();
      }}
    >
      <div className="fg-image-lightbox-bar">
        <span className="fg-image-lightbox-title">{image.name}</span>
        <button
          type="button"
          className="fg-image-lightbox-close"
          data-image-lightbox-close="true"
          aria-label="关闭图片预览"
          onClick={onClose}
        >
          <ShellIcon name="close" />
        </button>
      </div>
      <div
        className="fg-image-lightbox-stage"
        onClick={(ev) => {
          if (ev.target === ev.currentTarget) onClose();
        }}
      >
        <img src={safeImagePreviewSrc(image.src)} alt={image.name} className="fg-image-lightbox-img" />
      </div>
    </div>,
    document.body,
  );
}

export function FinGPTFullscreenReader({
  full,
  sourcesOpen,
  activeSource,
  locateToken,
  hasWorkspaceFiles,
  sessionId,
  historyId,
  allAuditFiles,
  m2,
  m2Enabled,
  queryRows,
  resolveAnswerSources,
  promoteButton,
  onToggleSources,
  onCloseSources,
  onOpenSource,
  onOpenExport,
  onOpenAuditFile,
  onClose,
}: {
  full?: FullReaderState;
  sourcesOpen: boolean;
  activeSource: number | null;
  locateToken: number;
  hasWorkspaceFiles: boolean;
  sessionId?: string;
  historyId?: string;
  allAuditFiles: WorkspaceFile[];
  m2?: FinGPTM2Api;
  m2Enabled: boolean;
  queryRows: TerminalModel['queryRows'];
  resolveAnswerSources: (roundSources?: Source[]) => Source[];
  promoteButton?: React.ReactNode;
  onToggleSources: () => void;
  onCloseSources: () => void;
  onOpenSource: (n: number) => void;
  onOpenExport: (report: ResearchExport) => void;
  onOpenAuditFile: (file: WorkspaceFile) => void;
  onClose: () => void;
}) {
  return (
    <GlassModal
      open={Boolean(full)}
      size="lg"
      className="fg-report-reader"
      title="全屏阅读"
      headerActions={
        full
          ? (() => {
              const headerSourceCount = resolveAnswerSources(full.report.sources).length;
              return (
                <div className="fg-reader-header-actions">
                  <Button
                    size="sm"
                    variant="ghost"
                    className="fg-reader-sources-toggle"
                    aria-pressed={sourcesOpen}
                    data-reader-sources-toggle="true"
                    onClick={onToggleSources}
                  >
                    <ShellIcon name="book" />
                    <span>来源{headerSourceCount > 0 ? ` ${headerSourceCount}` : ''}</span>
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    aria-label="复制全文"
                    data-tooltip="复制全文"
                    onClick={() => {
                      if (typeof navigator === 'undefined' || !navigator.clipboard?.writeText) {
                        notifyToast('当前环境不支持自动复制', { tone: 'error' });
                        return;
                      }
                      void navigator.clipboard
                        .writeText(full.report.markdown)
                        .then(() => notifyToast('已复制回答'))
                        .catch(() => notifyToast('复制失败', { tone: 'error' }));
                    }}
                  >
                    <ShellIcon name="copy" />
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => onOpenExport(full.report)}>
                    <ShellIcon name="download" />
                    <span>导出</span>
                  </Button>
                  {promoteButton}
                </div>
              );
            })()
          : undefined
      }
      onClose={onClose}
    >
      {full &&
        (() => {
          const readerSources = resolveAnswerSources(full.report.sources);
          const readerSplit = splitSources(full.report.markdown || '', readerSources, hasWorkspaceFiles);
          const readerMarkdown = readerSplit.text;
          const tocItems: Array<{ level: 2 | 3; text: string }> = [];
          let inFence = false;
          for (const rawLine of readerMarkdown.split('\n')) {
            if (/^\s*```/.test(rawLine)) {
              inFence = !inFence;
              continue;
            }
            if (inFence) continue;
            const m = rawLine.match(/^(#{2,3})\s+(.+?)\s*#*$/);
            if (m) {
              const clean = m[2].replace(/[*_`]/g, '').trim();
              if (clean) tocItems.push({ level: m[1].length as 2 | 3, text: clean });
            }
          }
          const scrollToHeading = (targetIdx: number, targetText: string) => {
            const dialogEl = document.querySelector('dialog.fg-report-reader[open]');
            if (!dialogEl) return;
            const norm = (s: string) => s.replace(/\s+/g, '').trim();
            const h34 = Array.from(dialogEl.querySelectorAll<HTMLElement>('.fg-body h3, .fg-body h4')).filter(
              (node) => !node.closest('.fg-chart-card'),
            );
            const allH = Array.from(dialogEl.querySelectorAll<HTMLElement>('.fg-body h2, .fg-body h3, .fg-body h4')).filter(
              (node) => !node.closest('.fg-chart-card'),
            );
            const wanted = norm(targetText);
            let el: HTMLElement | undefined = h34[targetIdx];
            if (!el || (wanted && !norm(el.textContent || '').includes(wanted))) {
              el =
                h34.find((node) => norm(node.textContent || '') === wanted) ||
                h34.find((node) => wanted && norm(node.textContent || '').startsWith(wanted)) ||
                allH.find((node) => norm(node.textContent || '') === wanted) ||
                allH.find((node) => wanted && norm(node.textContent || '').includes(wanted)) ||
                h34[targetIdx];
            }
            const tocButtons = dialogEl.querySelectorAll<HTMLButtonElement>('.fg-reader-toc button');
            tocButtons.forEach((btn, i) => {
              if (i === targetIdx) btn.setAttribute('data-active', 'true');
              else btn.removeAttribute('data-active');
            });
            if (!el) return;
            const scrollHost =
              dialogEl.querySelector<HTMLElement>('.fg-reader-article') ||
              dialogEl.querySelector<HTMLElement>('.rwb-dialog-body');
            if (scrollHost && typeof scrollHost.scrollTo === 'function') {
              const hostRect = scrollHost.getBoundingClientRect();
              const elRect = el.getBoundingClientRect();
              const nextTop = scrollHost.scrollTop + (elRect.top - hostRect.top) - 24;
              scrollHost.scrollTo({ top: Math.max(0, nextTop), behavior: 'smooth' });
            } else if (typeof el.scrollIntoView === 'function') {
              el.scrollIntoView({ behavior: 'smooth', block: 'start' });
            }
          };
          const hasToc = tocItems.length >= 2;
          const layoutClass = ['fg-reader-layout', hasToc ? 'has-toc' : '', sourcesOpen ? 'has-sources' : '']
            .filter(Boolean)
            .join(' ');
          return (
            <div className={layoutClass}>
              {hasToc && (
                <nav className="fg-reader-toc" aria-label="报告目录">
                  <div className="fg-reader-toc-label">目录</div>
                  <ol>
                    {tocItems.map((item, idx) => (
                      <li key={`${item.text}-${idx}`} data-level={item.level}>
                        <button type="button" onClick={() => scrollToHeading(idx, item.text)}>
                          {item.text}
                        </button>
                      </li>
                    ))}
                  </ol>
                </nav>
              )}
              <div className="fg-reader-article">
                <FinGPTMarkdown
                  text={readerMarkdown}
                  sources={readerSources}
                  sourceDetails={readerSplit.details}
                  queryRows={queryRows}
                  historyId={historyId}
                  sessionId={sessionId}
                  workspaceFiles={allAuditFiles}
                  m2={m2}
                  onOpenAuditFile={m2Enabled ? onOpenAuditFile : undefined}
                  onOpenWorkspaceFile={
                    m2Enabled
                      ? (file) => {
                          onClose();
                          onOpenAuditFile(file);
                        }
                      : undefined
                  }
                  open={onOpenSource}
                />
              </div>
              {sourcesOpen && (
                <FinGPTReaderSourcesPanel
                  sources={readerSources}
                  activeIndex={activeSource}
                  locateToken={locateToken}
                  historyId={historyId}
                  queryRows={queryRows}
                  onClose={onCloseSources}
                />
              )}
            </div>
          );
        })()}
    </GlassModal>
  );
}
