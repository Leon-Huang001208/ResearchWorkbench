import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { ShellIcon } from './icons';
import { sanitizeHref } from './workspace-utils';
import type { ResearchSource } from './fingpt-m2-types';
import {
  SNAPSHOT_COLUMN_LABELS,
  formatSnapshotCell,
  formatSourceDateShort,
  humanizeSourceProvider,
  humanizeSourceTitle,
  parseDataHubMachineExcerpt,
  pickSnapshotColumns,
} from './FinGPTResearchPanel';

export interface CitationHoverPayload {
  index: number;
  source: ResearchSource;
  detail?: string;
  top: number;
  left: number;
  anchorCenterX?: number;
  boundsWidth?: number;
  below: boolean;
  portalContainer?: HTMLElement | null;
}

function stripInlineMarkdown(raw: string): string {
  return String(raw || '')
    .replace(/\[([^\]]+)\]\s*\([^)]+\)/g, '$1')
    .replace(/[*_`~]+/g, '')
    .replace(/\s+/g, ' ')
    .trim();
}

export function CitationHoverCard({
  payload,
  historyId,
  queryRows,
  onLocateSource,
  onKeepOpen,
  onScheduleClose,
  onClose,
}: {
  payload: CitationHoverPayload;
  historyId?: string;
  queryRows?: (datasetId: string, historyId?: string, rowOffset?: number) => Promise<Record<string, unknown>[]>;
  onLocateSource: (index: number) => void;
  onKeepOpen: () => void;
  onScheduleClose: () => void;
  onClose: () => void;
}) {
  const { index, source, detail, top, left, anchorCenterX, boundsWidth, below } = payload;
  const [rows, setRows] = useState<Record<string, unknown>[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [snapshotOpen, setSnapshotOpen] = useState(false);
  const [resolvedLeft, setResolvedLeft] = useState<number>(left);
  const cardRef = useRef<HTMLDivElement>(null);
  const activeKeyRef = useRef('');
  const cardKey = `${index}:${source.id}:${source.datasetId || ''}:${source.row_offset ?? ''}`;

  useLayoutEffect(() => {
    const el = cardRef.current;
    const width = el?.offsetWidth || 0;
    const containerW = boundsWidth || (typeof window !== 'undefined' ? window.innerWidth : 1280);
    if (width > 0 && typeof anchorCenterX === 'number') {
      const centered = anchorCenterX - width / 2;
      setResolvedLeft(Math.round(Math.max(12, Math.min(containerW - width - 12, centered))));
    } else if (width > 0) {
      setResolvedLeft(Math.round(Math.max(12, Math.min(containerW - width - 12, left))));
    } else {
      setResolvedLeft(Math.round(left));
    }
  }, [left, anchorCenterX, boundsWidth, cardKey, snapshotOpen]);

  useEffect(() => {
    if (activeKeyRef.current !== cardKey) {
      activeKeyRef.current = cardKey;
      setRows(null);
      setError('');
      setLoading(false);
      setSnapshotOpen(false);
    }
  }, [cardKey]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onClose]);

  const url = sanitizeHref(source.url);
  const displayTitle = stripInlineMarkdown(
    source.sourceKind === 'datahub'
      ? humanizeSourceTitle(source.title || source.id)
      : source.title || source.id,
  );
  const providerOrigin =
    humanizeSourceProvider(source) ||
    (source.sourceKind === 'web' ? '外部网页' : source.sourceKind === 'document' ? '文档' : 'DataHub');
  const machineExcerpt =
    source.sourceKind === 'datahub'
      ? parseDataHubMachineExcerpt(source.excerpt)
      : { recordLabel: '', rowCount: null, isMachineDump: false };
  const dateLabel = formatSourceDateShort(source.sourceDate || source.asof || '');

  const metaParts: string[] = [];
  const pushUniqueMeta = (part?: string) => {
    const clean = (part || '').trim();
    if (!clean || clean === displayTitle) return;
    if (metaParts.some((existing) => existing.toLowerCase() === clean.toLowerCase())) return;
    metaParts.push(clean);
  };
  pushUniqueMeta(providerOrigin);
  if (source.sourceKind === 'web' && !/网页/.test(providerOrigin)) pushUniqueMeta('外部网页');
  if (source.sourceKind === 'document' && !/文档/.test(providerOrigin)) pushUniqueMeta('文档');
  if (machineExcerpt.recordLabel) pushUniqueMeta(machineExcerpt.recordLabel);
  if (dateLabel) pushUniqueMeta(dateLabel);

  const rawSummary = (machineExcerpt.isMachineDump ? detail || '' : source.excerpt || detail || '').trim();
  const cleanedSummary = parseDataHubMachineExcerpt(rawSummary).isMachineDump ? '' : stripInlineMarkdown(rawSummary);
  const summaryText = cleanedSummary && cleanedSummary !== displayTitle ? cleanedSummary : '';

  const snapshotColumns = rows?.length ? pickSnapshotColumns(rows, 6) : [];

  const handleToggleSnapshot = async () => {
    if (!source.datasetId || !queryRows) return;
    if (rows) {
      setSnapshotOpen((prev) => !prev);
      return;
    }
    setLoading(true);
    setError('');
    try {
      const result = await queryRows(source.datasetId, historyId, source.row_offset);
      if (!result || !result.length) {
        setError('暂无可预览的原始快照行。');
      } else {
        setRows(result.slice(0, 5));
        setSnapshotOpen(true);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : '快照读取失败');
    } finally {
      setLoading(false);
    }
  };

  if (typeof document === 'undefined' || !document.body) return null;

  const inDialog = Boolean(payload.portalContainer && payload.portalContainer.isConnected);
  const portalTarget = inDialog && payload.portalContainer ? payload.portalContainer : document.body;

  return createPortal(
    <div
      ref={cardRef}
      className={`fg-citation-hover-card ${below ? 'is-below' : 'is-above'}`}
      role="dialog"
      aria-label={`引用 S${index} 来源溯源`}
      data-citation-hover-card={`S${index}`}
      data-in-dialog={inDialog ? 'true' : undefined}
      style={{ top: `${top}px`, left: `${resolvedLeft}px` }}
      onMouseEnter={onKeepOpen}
      onMouseLeave={onScheduleClose}
    >
      <div className="fg-citation-hover-head">
        <span className="fg-citation-hover-badge is-num">[{index}]</span>
        <div className="fg-citation-hover-title">
          {url ? (
            <a href={url} target="_blank" rel="noopener noreferrer">
              <span>{displayTitle}</span>
              <ShellIcon name="externalLink" />
            </a>
          ) : (
            <span>{displayTitle}</span>
          )}
        </div>
        <button
          type="button"
          className="fg-citation-hover-close"
          aria-label="关闭来源溯源浮层"
          onClick={onClose}
        >
          <ShellIcon name="close" />
        </button>
      </div>
      {metaParts.length > 0 && (
        <div className="fg-citation-hover-meta is-num">{metaParts.join(' · ')}</div>
      )}
      {summaryText && <p className="fg-citation-hover-excerpt">{summaryText}</p>}
      {error && (
        <small className="fg-citation-hover-error" role="alert">
          {error}
        </small>
      )}
      {snapshotOpen && rows && (
        <div className="fg-citation-hover-snapshot" data-citation-snapshot-rows="true">
          <small>
            {source.row_offset === undefined
              ? `原始快照前 ${rows.length} 行`
              : `原始快照第 ${source.row_offset + 1} 行`}
          </small>
          {snapshotColumns.length > 0 ? (
            <div className="fg-citation-hover-table-wrap">
              <table className="fg-citation-hover-table">
                <thead>
                  <tr>
                    {snapshotColumns.map((col) => (
                      <th key={col}>
                        {SNAPSHOT_COLUMN_LABELS[col.toLowerCase()] || SNAPSHOT_COLUMN_LABELS[col] || col}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row, rIdx) => (
                    <tr key={rIdx}>
                      {snapshotColumns.map((col) => {
                        const cell = formatSnapshotCell(col, row?.[col], row);
                        return (
                          <td
                            key={col}
                            className={cell.numeric || cell.tabular ? 'is-num' : undefined}
                            data-tone={cell.tone}
                          >
                            {cell.text}
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <pre>{JSON.stringify(rows, null, 2)}</pre>
          )}
        </div>
      )}
      <div className="fg-citation-hover-actions">
        {source.datasetId && queryRows && (
          <button
            type="button"
            className="fg-citation-hover-action"
            data-citation-snapshot-btn="true"
            disabled={loading}
            onClick={() => void handleToggleSnapshot()}
          >
            <ShellIcon name="table" />
            <span>{loading ? '读取中…' : snapshotOpen ? '收起快照' : '查看原始快照'}</span>
          </button>
        )}
        {url && (
          <a
            className="fg-citation-hover-ext"
            href={url}
            target="_blank"
            rel="noopener noreferrer"
          >
            <span>打开原文</span>
            <ShellIcon name="externalLink" />
          </a>
        )}
        <button
          type="button"
          className="fg-citation-hover-locate"
          data-citation-locate-btn="true"
          onClick={() => {
            onClose();
            onLocateSource(index);
          }}
        >
          <span>在来源栏定位</span>
          <span aria-hidden="true">→</span>
        </button>
      </div>
    </div>,
    portalTarget,
  );
}
