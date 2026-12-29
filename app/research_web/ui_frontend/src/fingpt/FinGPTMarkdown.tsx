import React, { useEffect, useRef, useState } from 'react';
import { Badge, Button } from '../components';
import { FileTypeIcon } from '../FileTypeIcon';
import { CitationHoverCard, type CitationHoverPayload } from '../FinGPTCitationCard';
import { FinGPTInteractiveChartLoader } from '../FinGPTInteractiveChart';
import { extractFinGPTWorkspaceFilePath, linkifyTickersInMarkdown, resolveFinGPTWorkspaceHref } from '../fingpt-ticker-links';
import { ShellIcon } from '../icons';
import { SafeMarkdown, sanitizeHref, type SafeMarkdownFigureInfo, type SafeMarkdownLinkInfo } from '../workspace-utils';
import type { FinGPTM2Api } from '../fingpt-m2-types';
import {
  buildWorkspaceFileLookup,
  categoryLabels,
  citationPattern,
  downloadBlob,
  errorText,
  formatFileSize,
  sourceNumber,
  workspaceFileIcon,
} from './fingpt-helpers';
import type { Source, TerminalModel, WorkspaceFile } from './fingpt-types';

export function SourceCard({
  item,
  n,
  t,
  focused,
  historyId,
  detail,
}: {
  detail?: string;
  item: Source;
  n: number;
  t: TerminalModel;
  focused: boolean;
  historyId?: string;
}) {
  const [rows, setRows] = useState<Record<string, unknown>[]>();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [expanded, setExpanded] = useState(false);
  const url = sanitizeHref(item.url);

  async function inspect() {
    if (rows || !item.datasetId) {
      setExpanded(!expanded);
      return;
    }
    setLoading(true);
    setError('');
    try {
      const result = await t.queryRows(item.datasetId, historyId, item.row_offset);
      if (!result.length) throw new Error('这条快照记录暂时无法读取。');
      setRows(result);
      setExpanded(true);
    } catch (e) {
      setError(errorText(e));
      t.log('source_unavailable');
    } finally {
      setLoading(false);
    }
  }

  const label = item.provider === 'ext_alphadesk' ? 'AlphaDesk' : item.provider;
  const kindBadge =
    item.sourceKind === 'datahub' ? (
      <Badge size="sm" tone="info" className="fg-source-kind" data-source-kind="datahub">
        DataHub
      </Badge>
    ) : item.sourceKind === 'web' ? (
      <Badge size="sm" tone="warning" className="fg-source-kind" data-source-kind="web">
        外部网页
      </Badge>
    ) : item.sourceKind === 'document' ? (
      <Badge size="sm" tone="neutral" className="fg-source-kind" data-source-kind="document">
        文档
      </Badge>
    ) : null;
  const metaParts = [item.channel, label, item.asof, item.accessedAt ? `访问时间 ${item.accessedAt}` : ''].filter(
    (v) => v && v !== item.title,
  );

  return (
    <li id={'fg-source-' + n} tabIndex={-1} data-active={focused} data-source-kind={item.sourceKind || undefined}>
      <span className="fg-source-id" aria-label={'S' + n}>
        S{n}
      </span>
      <div className="fg-source-body" data-snapshot={Boolean(item.datasetId)}>
        <div className="fg-source-head">
          <strong>
            {url ? (
              <a href={url} target="_blank" rel="noopener noreferrer">
                {item.title || item.id}
                {item.sourceKind === 'web' && <ShellIcon name="externalLink" />}
              </a>
            ) : (
              item.title || item.id
            )}
          </strong>
          {kindBadge}
        </div>

        {detail ? (
          <details className="fg-source-detail">
            <summary>
              {detail
                .split(/\s+·\s+/)
                .filter((part) => /日期|时间|截至|核验|验证|\d{4}-\d\d-/.test(part))
                .join(' · ') || '来源详情'}
            </summary>
            <small>{[item.channel, label].filter((v) => v && !detail.includes(v)).join(' · ')}</small>
            <p>{detail}</p>
            {item.asof && <small>来源时间 {item.asof}</small>}
          </details>
        ) : (
          <small className="fg-ref-meta">{metaParts.join(' · ')}</small>
        )}
        {item.excerpt && <p>{item.excerpt}</p>}
        {item.datasetId && (
          <Button
            size="sm"
            variant="ghost"
            className="fg-preview-data"
            aria-label={expanded ? '收起数据' : '查看数据'}
            data-tooltip={expanded ? '收起数据' : '查看数据'}
            pending={loading}
            onClick={() => void inspect()}
          >
            {expanded ? '收起' : '查看'}
          </Button>
        )}
        {error && <small role="alert">{error}</small>}
        {expanded && rows && (
          <div className="fg-source-rows">
            <small>{item.row_offset === undefined ? '快照前 ' + rows.length + ' 条' : '原始快照第 ' + (item.row_offset + 1) + ' 条'}</small>
            <pre>{JSON.stringify(rows, null, 2)}</pre>
          </div>
        )}
      </div>
    </li>
  );
}

export function WorkspaceFileRow({ file }: { file: WorkspaceFile }) {
  const [open, setOpen] = useState(false);
  const [previewText, setPreviewText] = useState<string | null>(null);
  const [previewError, setPreviewError] = useState('');
  const [loadingPreview, setLoadingPreview] = useState(false);
  const previewHref = sanitizeHref(file.previewUrl);
  const downloadHref = sanitizeHref(file.downloadUrl || file.previewUrl);
  const isImage = (file.mimeType && file.mimeType.startsWith('image/')) || /\.(png|jpe?g|svg|webp|gif)$/i.test(file.name);
  const isTextPreviewable = !isImage && /\.(md|txt|py|csv|json|js|mjs|ts|tsx|log|yaml|yml|sql|html|css)$/i.test(file.name);

  async function togglePreview() {
    if (open) {
      setOpen(false);
      return;
    }
    setOpen(true);
    if (isImage || !isTextPreviewable || previewText !== null || !previewHref) return;
    setLoadingPreview(true);
    setPreviewError('');
    try {
      const res = await fetch(previewHref, { credentials: 'same-origin' });
      if (!res.ok) throw new Error(`无法预览（HTTP ${res.status}）`);
      setPreviewText((await res.text()).slice(0, 24000));
    } catch (err) {
      setPreviewError(errorText(err));
    } finally {
      setLoadingPreview(false);
    }
  }

  return (
    <li className="fg-workspace-file-row" data-workspace-file={file.path}>
      <div className="fg-workspace-file-head">
        <ShellIcon name={workspaceFileIcon(file.name, file.mimeType)} />
        <span className="fg-workspace-file-name" data-tooltip={file.path}>
          {file.name}
        </span>
        <Badge size="sm" tone="neutral">
          {categoryLabels[file.category] || file.category}
        </Badge>
        {formatFileSize(file.sizeBytes) && <small className="is-num">{formatFileSize(file.sizeBytes)}</small>}
        <div className="fg-workspace-file-actions">
          {previewHref && (isImage || isTextPreviewable) && (
            <Button size="sm" variant="ghost" aria-expanded={open} pending={loadingPreview} onClick={() => void togglePreview()}>
              {open ? '收起' : '预览'}
            </Button>
          )}
          {downloadHref && (
            <a
              className="rwb-button"
              data-variant="ghost"
              data-size="sm"
              href={downloadHref}
              download={file.name}
              aria-label={`下载 ${file.name}`}
              data-tooltip="下载"
            >
              <ShellIcon name="download" />
            </a>
          )}
        </div>
      </div>
      {open && (
        <div className="fg-workspace-preview">
          {isImage && previewHref && <img src={previewHref} alt={file.name} />}
          {previewError && (
            <small role="alert" className="fg-error">
              {previewError}
            </small>
          )}
          {!isImage && previewText !== null && <pre>{previewText}</pre>}
        </div>
      )}
    </li>
  );
}

export function FinGPTMarkdown({
  text,
  sources,
  open,
  sessionId,
  workspaceFiles,
  m2,
  onOpenAuditFile,
  onOpenWorkspaceFile,
  sourceDetails,
  queryRows,
  historyId,
}: {
  text: string;
  sources: Source[];
  open: (index: number) => void;
  sessionId?: string;
  workspaceFiles?: WorkspaceFile[];
  m2?: FinGPTM2Api;
  onOpenAuditFile?: (file: WorkspaceFile) => void;
  onOpenWorkspaceFile?: (file: WorkspaceFile) => void;
  sourceDetails?: Map<number, string>;
  queryRows?: TerminalModel['queryRows'];
  historyId?: string;
}) {
  const [citationHover, setCitationHover] = useState<CitationHoverPayload | null>(null);
  const citeOpenTimerRef = useRef<number | null>(null);
  const citeCloseTimerRef = useRef<number | null>(null);

  const clearCitationTimers = () => {
    if (citeOpenTimerRef.current !== null) {
      window.clearTimeout(citeOpenTimerRef.current);
      citeOpenTimerRef.current = null;
    }
    if (citeCloseTimerRef.current !== null) {
      window.clearTimeout(citeCloseTimerRef.current);
      citeCloseTimerRef.current = null;
    }
  };

  useEffect(() => () => clearCitationTimers(), []);

  const findSourceByIndex = (n: number): Source | undefined =>
    sources.find((s, i) => sourceNumber(s, i) === n) || sources[n - 1];

  const openCitationHoverForAnchor = (anchor: HTMLAnchorElement, immediate = false) => {
    const href = anchor.getAttribute('href') || '';
    if (!href.startsWith('#fg-source-')) return;
    const n = Number(href.slice(11));
    if (!Number.isFinite(n) || n <= 0) return;
    const matched = findSourceByIndex(n);
    if (!matched) return;
    const show = () => {
      const dialogHost = anchor.closest?.('dialog[open]') as HTMLElement | null;
      const rect = typeof anchor.getBoundingClientRect === 'function' ? anchor.getBoundingClientRect() : null;
      const vw = typeof window !== 'undefined' ? window.innerWidth : 1280;
      const vh = typeof window !== 'undefined' ? window.innerHeight : 800;
      const hostRect =
        dialogHost && typeof dialogHost.getBoundingClientRect === 'function' ? dialogHost.getBoundingClientRect() : null;
      const originX = hostRect ? hostRect.left : 0;
      const originY = hostRect ? hostRect.top : 0;
      const boundsW = hostRect ? hostRect.width : vw;
      const boundsH = hostRect ? hostRect.height : vh;
      const estW = Math.min(352, Math.max(240, boundsW - 24));
      const relAnchorTop = rect ? rect.top - originY : 96;
      const relAnchorBottom = rect ? rect.bottom - originY : 112;
      const anchorCenterX = rect ? rect.left - originX + rect.width / 2 : 180;
      const below = !rect || relAnchorTop < 180;
      const rawTop = below ? relAnchorBottom + 8 : relAnchorTop - 8;
      const top = Math.round(Math.max(12, Math.min(boundsH - 12, rawTop)));
      const rawLeft = anchorCenterX - estW / 2;
      const left = Math.round(Math.max(12, Math.min(boundsW - estW - 12, rawLeft)));
      setCitationHover({
        index: n,
        source: matched,
        detail: sourceDetails?.get(n),
        top,
        left,
        anchorCenterX,
        boundsWidth: boundsW,
        below,
        portalContainer: dialogHost || null,
      });
    };
    clearCitationTimers();
    if (immediate) show();
    else citeOpenTimerRef.current = window.setTimeout(show, 180);
  };

  const scheduleCitationClose = () => {
    clearCitationTimers();
    citeCloseTimerRef.current = window.setTimeout(() => setCitationHover(null), 220);
  };

  const expandedMultiCitations = text.replace(/\[(S\d+(?:\s*[,，、;；]\s*S\d+)+)\](?!\()/g, (_full: string, inner: string) =>
    inner
      .split(/\s*[,，、;；]\s*/)
      .map((item: string) => `[${item.trim()}]`)
      .join(''),
  );
  const withCitations = expandedMultiCitations.replace(
    new RegExp(citationPattern.source + String.raw`(?!\()`, 'g'),
    (token: string, id: string) => {
      const index = sources.findIndex(
        (s, i) => s.id === id || 'S' + sourceNumber(s, i) === id || (s.datasetId && 'dataset:' + s.datasetId === id),
      );
      if (index < 0) return token;
      const n = sourceNumber(sources[index], index);
      return '[' + n + '](#fg-source-' + n + ')';
    },
  );
  const content = linkifyTickersInMarkdown(withCitations);
  const resolveWorkspace = (raw: string) => resolveFinGPTWorkspaceHref(raw, sessionId);
  const allFiles = workspaceFiles || [];

  const handleFigureClick = onOpenAuditFile
    ? (fig: SafeMarkdownFigureInfo) => {
        onOpenAuditFile(buildWorkspaceFileLookup(fig.rawSrc, fig.resolvedSrc, allFiles, sessionId));
      }
    : undefined;

  const renderCustomFigure = (fig: SafeMarkdownFigureInfo) => {
    if (!/\.chart\.json$/i.test(fig.rawSrc)) return null;
    const matched = buildWorkspaceFileLookup(fig.rawSrc, fig.resolvedSrc, allFiles, sessionId);
    return (
      <FinGPTInteractiveChartLoader
        rawPath={fig.rawSrc}
        resolvedUrl={fig.resolvedSrc}
        alt={fig.alt}
        sessionId={sessionId}
        m2={m2}
        lineageFile={matched}
        onZoom={onOpenAuditFile}
        onOpenLineageFile={
          onOpenAuditFile ? (relPath) => onOpenAuditFile(buildWorkspaceFileLookup(relPath, undefined, allFiles, sessionId)) : undefined
        }
      />
    );
  };

  const renderLink = onOpenWorkspaceFile
    ? (link: SafeMarkdownLinkInfo) => {
        const relPath = extractFinGPTWorkspaceFilePath(link.rawHref, allFiles);
        if (!relPath) return null;
        const matched = buildWorkspaceFileLookup(relPath, link.resolvedHref, allFiles, sessionId);
        const safeHref = sanitizeHref(link.resolvedHref || matched.previewUrl || resolveWorkspace(matched.path)) || '#';
        return (
          <a
            className="fg-inline-file-link"
            href={safeHref}
            data-workspace-file-link={matched.path}
            data-tooltip={matched.path}
            onClick={(e) => {
              e.preventDefault();
              e.stopPropagation();
              onOpenWorkspaceFile(matched);
            }}
          >
            <FileTypeIcon name={matched.name} mimeType={matched.mimeType} sourceType={matched.sourceType} size={14} />
            <span className="fg-inline-file-link-label">{link.label}</span>
          </a>
        );
      }
    : undefined;

  const renderFigureFooter = onOpenAuditFile
    ? (fig: SafeMarkdownFigureInfo) => {
        const matched = buildWorkspaceFileLookup(fig.rawSrc, fig.resolvedSrc, allFiles, sessionId);
        const dataPath = matched.lineage?.dataPaths?.[0];
        const scriptPath = matched.lineage?.scriptPath;
        return (
          <div className="fg-figure-audit" data-figure-audit="">
            <Button
              size="sm"
              variant="ghost"
              className="fg-figure-audit-btn"
              data-figure-action="zoom"
              onClick={() => onOpenAuditFile(matched)}
            >
              <ShellIcon name="maximize" />
              放大原图
            </Button>
            {dataPath && (
              <Button
                size="sm"
                variant="ghost"
                className="fg-figure-audit-btn"
                data-figure-action="data"
                data-lineage-path={dataPath}
                onClick={() => onOpenAuditFile(buildWorkspaceFileLookup(dataPath, undefined, allFiles, sessionId))}
              >
                <ShellIcon name="table" />
                查看数据
              </Button>
            )}
            {scriptPath && (
              <Button
                size="sm"
                variant="ghost"
                className="fg-figure-audit-btn"
                data-figure-action="script"
                data-lineage-path={scriptPath}
                onClick={() => onOpenAuditFile(buildWorkspaceFileLookup(scriptPath, undefined, allFiles, sessionId))}
              >
                <ShellIcon name="code" />
                查看脚本
              </Button>
            )}
          </div>
        );
      }
    : undefined;

  return (
    <>
      <div
        className="fg-body"
        onClick={(event) => {
          const href = (event.target as HTMLElement).closest('a')?.getAttribute('href');
          if (href?.startsWith('#fg-source-')) {
            event.preventDefault();
            clearCitationTimers();
            setCitationHover(null);
            open(Number(href.slice(11)));
          }
        }}
        onMouseOver={(event) => {
          const anchor = (event.target as HTMLElement | null)?.closest?.('a[href^="#fg-source-"]') as HTMLAnchorElement | null;
          if (!anchor) return;
          openCitationHoverForAnchor(anchor, false);
        }}
        onMouseOut={(event) => {
          const anchor = (event.target as HTMLElement | null)?.closest?.('a[href^="#fg-source-"]');
          if (!anchor) return;
          const related = event.relatedTarget as HTMLElement | null;
          if (related && anchor.contains(related)) return;
          scheduleCitationClose();
        }}
        onFocusCapture={(event) => {
          const anchor = (event.target as HTMLElement | null)?.closest?.('a[href^="#fg-source-"]') as HTMLAnchorElement | null;
          if (!anchor) return;
          openCitationHoverForAnchor(anchor, true);
        }}
        onBlurCapture={(event) => {
          const anchor = (event.target as HTMLElement | null)?.closest?.('a[href^="#fg-source-"]');
          if (!anchor) return;
          scheduleCitationClose();
        }}
      >
        <SafeMarkdown
          content={content}
          resolveHref={resolveWorkspace}
          resolveImageSrc={resolveWorkspace}
          onFigureClick={handleFigureClick}
          renderFigureFooter={renderFigureFooter}
          renderCustomFigure={renderCustomFigure}
          renderLink={renderLink}
        />
      </div>
      {citationHover && (
        <CitationHoverCard
          payload={citationHover}
          historyId={historyId || sessionId}
          queryRows={queryRows}
          onLocateSource={open}
          onKeepOpen={clearCitationTimers}
          onScheduleClose={scheduleCitationClose}
          onClose={() => {
            clearCitationTimers();
            setCitationHover(null);
          }}
        />
      )}
    </>
  );
}

export function NoteFile({
  name,
  body,
  refs,
  open,
}: {
  name: string;
  body: string;
  refs: Source[];
  open: (n: number) => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const filename = name.replace(/[\\/:*?"<>|\r\n]/g, '_').slice(0, 72).replace(/\.md$/i, '') + '.md';
  return (
    <div className="fg-note">
      <Button size="sm" variant="ghost" className="fg-note-button" aria-expanded={expanded} onClick={() => setExpanded((v) => !v)}>
        {name}
      </Button>
      {expanded && (
        <div className="fg-note-body">
          <FinGPTMarkdown text={body} sources={refs} open={open} />
          <Button size="sm" onClick={() => downloadBlob(new Blob([body], { type: 'text/markdown;charset=utf-8' }), filename)}>
            下载
          </Button>
        </div>
      )}
    </div>
  );
}
