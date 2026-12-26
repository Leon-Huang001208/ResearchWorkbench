import React, { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Badge, Button } from './components';
import { ShellIcon } from './icons';
import { sanitizeHref } from './workspace-utils';
import type { ResearchSource } from './fingpt-m2-types';

export interface CitationHoverPayload {
  index: number;
  source: ResearchSource;
  detail?: string;
  top: number;
  left: number;
  below: boolean;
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
  const { index, source, detail, top, left, below } = payload;
  const [rows, setRows] = useState<Record<string, unknown>[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [snapshotOpen, setSnapshotOpen] = useState(false);
  const activeKeyRef = useRef('');
  const cardKey = `${index}:${source.id}:${source.datasetId || ''}:${source.row_offset ?? ''}`;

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
  const providerLabel = source.provider === 'ext_alphadesk' ? 'AlphaDesk' : source.provider;
  const metaParts = [
    source.institution,
    source.channel,
    providerLabel,
    source.asof || source.sourceDate,
    source.accessedAt ? `访问 ${source.accessedAt}` : '',
  ].filter((v): v is string => Boolean(v && v !== source.title));
  const summaryText = (source.excerpt || detail || '').trim();

  const kindBadge =
    source.sourceKind === 'datahub' ? (
      <Badge size="sm" tone="info" className="fg-source-kind" data-source-kind="datahub">
        DataHub
      </Badge>
    ) : source.sourceKind === 'web' ? (
      <Badge size="sm" tone="warning" className="fg-source-kind" data-source-kind="web">
        外部网页
      </Badge>
    ) : source.sourceKind === 'document' ? (
      <Badge size="sm" tone="neutral" className="fg-source-kind" data-source-kind="document">
        文档
      </Badge>
    ) : null;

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

  return createPortal(
    <div
      className={`fg-citation-hover-card ${below ? 'is-below' : 'is-above'}`}
      role="dialog"
      aria-label={`引用 S${index} 来源溯源`}
      data-citation-hover-card={`S${index}`}
      style={{ top: `${top}px`, left: `${left}px` }}
      onMouseEnter={onKeepOpen}
      onMouseLeave={onScheduleClose}
    >
      <div className="fg-citation-hover-head">
        <span className="fg-citation-hover-badge is-num">S{index}</span>
        {kindBadge}
        <button
          type="button"
          className="fg-citation-hover-close"
          aria-label="关闭来源溯源浮层"
          onClick={onClose}
        >
          <ShellIcon name="close" />
        </button>
      </div>
      <div className="fg-citation-hover-title">
        {url ? (
          <a href={url} target="_blank" rel="noopener noreferrer">
            <span>{source.title || source.id}</span>
            <ShellIcon name="externalLink" />
          </a>
        ) : (
          <span>{source.title || source.id}</span>
        )}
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
              ? `原始快照前 ${rows.length} 条`
              : `原始快照第 ${source.row_offset + 1} 行`}
          </small>
          <pre>{JSON.stringify(rows, null, 2)}</pre>
        </div>
      )}
      <div className="fg-citation-hover-actions">
        {source.datasetId && queryRows && (
          <Button
            size="sm"
            variant="ghost"
            className="fg-citation-hover-action"
            data-citation-snapshot-btn="true"
            pending={loading}
            onClick={() => void handleToggleSnapshot()}
          >
            <ShellIcon name="table" />
            <span>{snapshotOpen ? '收起快照' : '查看原始快照'}</span>
          </Button>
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
    document.body,
  );
}
